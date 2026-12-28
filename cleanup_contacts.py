#!/usr/bin/env python3
"""Retroactively clean public.contacts with contact_quality rules.

Dry-run by default: reports what would be deleted/normalized without touching
the database. Pass --apply to execute.

- delete: values contact_quality rejects (masked ``***``, fake numbers,
  invalid emails, asset-name emails, malformed sns URLs)
- normalize: values that clean to a different canonical form (e.g. ``82-02-...``
  -> ``02-...``); if the normalized value already exists for the same
  (crno, contact_type), the redundant row is deleted instead.

usage:
  python cleanup_contacts.py                # dry-run report
  python cleanup_contacts.py --apply        # execute deletes
  python cleanup_contacts.py --apply --normalize  # execute deletes + normalizations
  python cleanup_contacts.py --types email  # restrict to one contact_type
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict

from psycopg2.extras import execute_values

from common import config
from dashboard import facets
from payload import contact_quality

ALL_TYPES = ("phone_number", "fax_number", "email", "sns")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="실제로 DELETE를 실행")
    parser.add_argument(
        "--normalize",
        action="store_true",
        help="--apply와 함께: 포맷 재정규화 UPDATE까지 실행 (기본은 삭제만)",
    )
    parser.add_argument(
        "--types",
        default=",".join(ALL_TYPES),
        help="쉼표로 구분한 contact_type 목록 (기본 전체)",
    )
    parser.add_argument("--samples", type=int, default=8, help="dry-run 샘플 출력 개수")
    parser.add_argument("--batch-size", type=int, default=5000)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    types = tuple(t.strip() for t in args.types.split(",") if t.strip())
    invalid = set(types) - set(ALL_TYPES)
    if invalid:
        raise SystemExit(f"unknown contact types: {sorted(invalid)}")

    connection = config.connect("uploader", application_name="cleanup_contacts")
    try:
        with connection.cursor(name="contacts_scan") as cursor:
            cursor.itersize = 50_000
            cursor.execute(
                "SELECT contacts_id, crno, contact_type, contact_value "
                "FROM public.contacts WHERE contact_type = ANY(%s) "
                "ORDER BY contacts_id",
                (list(types),),
            )
            rows = cursor.fetchall()

        existing: set[tuple[str, str, str]] = {
            (crno, ctype, value) for _, crno, ctype, value in rows
        }
        delete_ids: list[int] = []
        delete_reasons: Counter[str] = Counter()
        delete_samples: dict[str, list[str]] = defaultdict(list)
        updates: list[tuple[int, str]] = []
        update_samples: list[str] = []

        for contacts_id, crno, ctype, value in rows:
            cleaned = contact_quality.clean_contact_value(ctype, value)
            if cleaned is None:
                delete_ids.append(contacts_id)
                delete_reasons[ctype] += 1
                if len(delete_samples[ctype]) < args.samples:
                    delete_samples[ctype].append(value)
                continue
            if cleaned == value:
                continue
            target_key = (crno, ctype, cleaned)
            if target_key in existing:
                # 정규화 결과가 이미 존재 → 이 행은 중복이므로 삭제
                delete_ids.append(contacts_id)
                delete_reasons[f"{ctype} (normalized duplicate)"] += 1
                continue
            existing.add(target_key)
            updates.append((contacts_id, cleaned))
            if len(update_samples) < args.samples:
                update_samples.append(f"{value!r} -> {cleaned!r}")

        total = len(rows)
        print(f"scanned: {total:,} rows (types={','.join(types)})")
        print(f"delete candidates: {len(delete_ids):,}")
        for reason, count in delete_reasons.most_common():
            print(f"  - {reason}: {count:,}")
            for sample in delete_samples.get(reason, []):
                print(f"      {sample!r}")
        print(f"normalize candidates: {len(updates):,}")
        for sample in update_samples:
            print(f"      {sample}")

        if not args.apply:
            print("\ndry-run only. rerun with --apply to execute.")
            return 0

        with connection.cursor() as cursor:
            for start in range(0, len(delete_ids), args.batch_size):
                chunk = delete_ids[start : start + args.batch_size]
                cursor.execute(
                    "DELETE FROM public.contacts WHERE contacts_id = ANY(%s)",
                    (chunk,),
                )
            normalized = 0
            if updates and args.normalize:
                execute_values(
                    cursor,
                    "UPDATE public.contacts AS c SET contact_value = v.val "
                    "FROM (VALUES %s) AS v(id, val) WHERE c.contacts_id = v.id",
                    updates,
                    page_size=args.batch_size,
                )
                normalized = len(updates)
        connection.commit()
        print(f"applied: deleted={len(delete_ids):,} normalized={normalized:,}")
        changed = facets.refresh_columns(facets.REFRESH_CONTACTS_SQL)
        print(f"dashboard list updated: {changed:,}")
        return 0
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
