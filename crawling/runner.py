"""수집 한 레인을 실행한다: 대상 조회 → 기업별 처리 → 묶음(50개)마다 DB 저장.

python -m crawling.runner --skip-existing      # 신규 기업만
python -m crawling.runner --no-status-filter   # 폐업·휴업까지 preprocessed 전체

여러 레인을 함께 돌리거나 대시보드에서 실행할 때는 run_pipeline_from_db.py가 이 모듈을 띄운다.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import closing
from pathlib import Path
from typing import Any

from common import stopping
from common.config import CRAWL_BACKUP_DIR, connect, env
from common.run_state import EXIT_STOPPED
from payload import backup, loader

from .http_gate import BROWSER_USER_AGENT, RequestGate, SourceClient, SourceUnavailable
from .progress import Progress
from .targets import FILTERED_SOURCE, UNFILTERED_SOURCE, Targets
from .worker import CompanyResult, Crawler

# 프록시 주소에는 비밀번호가 들어 있다. 명령행 인자는 다른 프로그램에도 보여서 환경변수로 받는다.
PROXY_ENV = "CRAWL_LANE_PROXY"
# 출처를 이만큼 연달아 읽지 못하면 수집을 멈춘다. 계속 두드려도 얻는 것이 없고
# 상대 사이트에 부담만 준다.
MAX_UNAVAILABLE_IN_A_ROW = 10
# 응답은 오는데 기업 정보 구역이 없는 화면만 이어질 때. 자료가 원래 없는 기업도 있어 넉넉히 잡는다.
MAX_UNREADABLE_IN_A_ROW = 30
CONNECTION_FAILURE_COOLDOWN = 30.0


class SourceDown(Exception):
    """출처를 계속 읽지 못해 수집을 멈춘다."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    target = parser.add_argument_group("수집 대상")
    target.add_argument("--limit", type=int, help="처리할 기업 수")
    target.add_argument("--skip-existing", action="store_true", help="이미 저장된 기업 제외")
    target.add_argument("--max-crno", default="", help="이 법인등록번호 미만만")
    target.add_argument(
        "--no-status-filter", action="store_true", help="폐업·휴업·비영리까지 전체를 대상으로"
    )
    target.add_argument("--shard-count", type=int, default=1, help="대상을 나눌 조각 수")
    target.add_argument("--shard-index", type=int, default=0, help="맡을 조각 번호 (0부터)")

    speed = parser.add_argument_group("속도")
    speed.add_argument("--workers", type=int, default=6, help="동시에 처리할 기업 수")
    speed.add_argument("--request-interval", type=float, default=1.0, help="사람인 요청 간격(초)")
    speed.add_argument("--request-jitter", type=float, default=0.2)
    speed.add_argument("--bizno-request-interval", type=float, default=0.0)
    speed.add_argument("--group-size", type=int, default=50, help="한 번에 저장할 기업 수")
    speed.add_argument("--group-pause", type=float, default=10.0, help="묶음 사이 쉬는 시간(초)")
    speed.add_argument("--blocked-cooldown", type=float, default=300.0, help="거절당했을 때 쉬는 시간(초)")
    speed.add_argument("--timeout", type=float, default=15, help="사람인·비즈노 응답 대기(초)")
    speed.add_argument("--homepage-timeout", type=float, default=10, help="홈페이지 첫 화면 대기(초)")

    parser.add_argument("--resolve-bizno", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--address-match-threshold", type=float, default=0.55)
    parser.add_argument("--user-agent", default=BROWSER_USER_AGENT)
    parser.add_argument("--payload-dir", type=Path, default=CRAWL_BACKUP_DIR, help="결과 사본 폴더")
    parser.add_argument("--progress-file", type=Path, help="진행 상황을 적을 파일")
    parser.add_argument("--stop-file", type=Path, help="이 파일이 생기면 저장하고 멈춘다")
    return parser


def parse_args() -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args()
    positive = ("workers", "group_size", "shard_count", "timeout", "homepage_timeout")
    non_negative = ("request_interval", "request_jitter", "bizno_request_interval", "group_pause", "blocked_cooldown")
    for name in positive:
        if getattr(args, name) <= 0:
            parser.error(f"--{name.replace('_', '-')}은(는) 0보다 커야 합니다")
    for name in non_negative:
        if getattr(args, name) < 0:
            parser.error(f"--{name.replace('_', '-')}은(는) 0 이상이어야 합니다")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit은 0보다 커야 합니다")
    if not 0 <= args.shard_index < args.shard_count:
        parser.error("--shard-index는 0부터 shard-count-1까지입니다")
    return args


def open_db() -> Any:
    return closing(connect("crawler", application_name="pyxis_crawler"))


def make_crawler(args: argparse.Namespace) -> Crawler:
    cooldowns = (args.blocked_cooldown, CONNECTION_FAILURE_COOLDOWN)
    gate = RequestGate(args.request_interval, args.request_jitter, *cooldowns)
    bizno_jitter = args.request_jitter if args.bizno_request_interval else 0.0
    bizno_gate = RequestGate(args.bizno_request_interval, bizno_jitter, *cooldowns)
    return Crawler(
        # 프록시는 사람인 요청에만 쓴다. 비즈노와 기업 홈페이지는 직접 연결한다.
        saramin=SourceClient(
            "사람인", gate, args.timeout, user_agent=args.user_agent, proxy=env(PROXY_ENV)
        ),
        bizno=SourceClient("비즈노", bizno_gate, args.timeout) if args.resolve_bizno else None,
        homepage_timeout=args.homepage_timeout,
        address_threshold=args.address_match_threshold,
        lookup_threads=args.workers,
    )


def save(results: list[CompanyResult], folder: Path) -> tuple[int, int]:
    """DB에 저장하고 파일 사본을 남긴다. (저장한 기업 수, 연락처 수)를 돌려준다."""
    if not results:
        return 0, 0
    with open_db() as connection:
        # 재수집 때 홈페이지나 출처를 제대로 읽지 못했다면 전에 얻은 연락처를 지우지 않는다
        partial = [result.company["crno"] for result in results if result.keep_existing]
        kept = loader.successful_crnos(connection, partial)
        results = [result for result in results if result.company["crno"] not in kept]
        companies = [result.company for result in results]
        contacts = [row for result in results for row in result.contacts]
        loader.validate_payloads(companies, contacts)
        loader.load_rows(connection, companies, contacts)
    if kept:
        print(f"홈페이지나 출처를 제대로 읽지 못해 기존 값을 유지: {len(kept)}개", flush=True)
    for result in results:
        backup.write_company(folder, result.company, result.contacts)
    return len(companies), len(contacts)


def store(results: list[CompanyResult], progress: Progress, folder: Path) -> None:
    with stopping.postponed():
        companies, contacts = save(results, folder)
        progress.saved += companies
        progress.contacts += contacts
        progress.write()
        print(f"저장: 기업 {companies}개, 연락처 {contacts}개", flush=True)


def in_finished_order(futures: Iterable[Future[CompanyResult]]) -> Iterator[Future[CompanyResult]]:
    """끝난 순서대로. 1초마다 깨어나므로 Windows에서도 중지 요청에 바로 반응한다."""
    pending = set(futures)
    while pending:
        done, pending = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
        yield from done


def crawl_group(
    executor: ThreadPoolExecutor,
    crawler: Crawler,
    rows: list[dict[str, str]],
    progress: Progress,
    folder: Path,
    suspects: list[CompanyResult],
) -> None:
    """suspects: 예상과 다른 화면을 받아 아직 저장하지 않은 결과.

    다음 기업이 제대로 읽히면 그 기업만의 문제이므로 저장한다. 계속 이어지면 차단된 것으로
    보고 버린다. '정보 없음'으로 저장하면 신규만 수집할 때 다시 시도하지 않기 때문이다.
    """
    futures: dict[Future[CompanyResult], dict[str, str]] = {
        executor.submit(crawler.process, row): row for row in rows
    }
    finished: list[CompanyResult] = []
    try:
        for future in in_finished_order(futures):
            name = futures[future]["company_name"]
            try:
                result = future.result()
            except SourceUnavailable as exc:
                status, reason = "retry", str(exc)
                progress.unavailable_in_a_row += 1
            except Exception as exc:  # noqa: BLE001 — 기업 하나의 오류로 전체를 멈추지 않는다
                status, reason = "error", f"처리 중 오류 ({type(exc).__name__})"
                print(f"  {name}: {type(exc).__name__}: {exc}", flush=True)
            else:
                status, reason = result.company["status"], result.reason
                progress.unavailable_in_a_row = 0
                suspects.append(result)
                if not result.unreadable:
                    finished += suspects
                    suspects.clear()
            progress.record(name, status, reason)
            progress.write()
            print(f"[{progress.done}/{progress.total}] {status}: {name} {reason}".rstrip(), flush=True)
            if progress.unavailable_in_a_row >= MAX_UNAVAILABLE_IN_A_ROW:
                raise SourceDown(f"{MAX_UNAVAILABLE_IN_A_ROW}개 기업을 연달아 읽지 못했습니다: {reason}")
            if len(suspects) >= MAX_UNREADABLE_IN_A_ROW:
                raise SourceDown(
                    f"사람인이나 비즈노에서 {MAX_UNREADABLE_IN_A_ROW}개 기업 연달아 예상과 다른 화면을 "
                    "받았습니다. 차단됐거나 사이트 화면이 바뀌었을 수 있습니다"
                )
    finally:
        # 도중에 멈춰도 이미 끝난 기업은 저장하고 나간다
        store(finished, progress, folder)


def run(args: argparse.Namespace) -> int:
    targets = Targets(
        skip_existing=args.skip_existing,
        max_crno=args.max_crno,
        shard_count=args.shard_count,
        shard_index=args.shard_index,
        source=UNFILTERED_SOURCE if args.no_status_filter else FILTERED_SOURCE,
    )
    with open_db() as connection:
        loader.validate_schema(connection)
        count = targets.count(connection)
    progress = Progress(args.progress_file, total=min(count, args.limit or count))
    progress.write()
    print(f"시작: {targets.source}에서 {progress.total:,}개", flush=True)

    crawler = make_crawler(args)
    executor = ThreadPoolExecutor(args.workers, thread_name_prefix="company")
    after = ""
    suspects: list[CompanyResult] = []
    try:
        while progress.done < progress.total:
            size = min(args.group_size, progress.total - progress.done)
            with open_db() as connection:
                rows = targets.fetch(connection, after_crno=after, size=size)
            if not rows:
                break
            after = rows[-1]["crno"]
            crawl_group(executor, crawler, rows, progress, args.payload_dir, suspects)
            if progress.done < progress.total:
                time.sleep(args.group_pause)
        if suspects:
            store(suspects, progress, args.payload_dir)
    except KeyboardInterrupt:
        print("중지 요청을 받아 멈춥니다. 끝난 기업까지 저장했습니다.", flush=True)
        return EXIT_STOPPED
    except SourceDown as exc:
        print(f"멈춥니다. {exc}. 읽지 못한 기업은 저장하지 않았으니 시간을 두고 다시 실행하세요.", flush=True)
        return 1
    finally:
        crawler.close()
        executor.shutdown(wait=True, cancel_futures=True)

    print(
        f"완료: 처리 {progress.done:,} / 저장 {progress.saved:,} / 연락처 {progress.contacts:,} / "
        f"다음에 다시 {progress.retry:,} / 오류 {progress.error:,}",
        flush=True,
    )
    return 1 if progress.error and not progress.saved else 0


def main() -> int:
    args = parse_args()
    stopping.listen(args.stop_file)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
