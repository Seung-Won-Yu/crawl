"""지어낸 회사들로 만든 표본 페이지.

실제 회사·담당자 정보를 쓰지 않는다.
- 도메인: 예약된 `.example`
- 전화번호: 배정되지 않는 국번(0·1로 시작)
- 법인등록번호: 9999로 시작, 사업자번호: 000으로 시작
"""
from __future__ import annotations

import html
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import requests

from .fake_web import Page

SARAMIN = "https://www.saramin.co.kr"
BIZNO = "https://bizno.net"


def search_url(searchword: str) -> str:
    query = urllib.parse.urlencode(
        {
            "search_area": "main",
            "search_done": "y",
            "search_optional_item": "n",
            "searchType": "search",
            "searchword": searchword,
        }
    )
    return f"{SARAMIN}/zf_user/search/company?{query}"


def saramin_search(*companies: dict[str, str]) -> str:
    items = []
    for company in companies:
        fields = "".join(
            f"<dl><dt>{html.escape(key)}</dt><dd>{html.escape(value)}</dd></dl>"
            for key, value in company.items()
            if key not in {"name", "href"}
        )
        items.append(
            '<div class="item_corp"><h2 class="corp_name">'
            f'<a href="{company["href"]}" title="{html.escape(company["name"])}">{html.escape(company["name"])}</a>'
            f'</h2><div class="corp_info">{fields}</div></div>'
        )
    return (
        '<html><body><section class="section_search" id="company_info">'
        '<div id="company_info_list" main-search="n"><div class="content">'
        + "".join(items)
        + "</div></div></section></body></html>"
    )


def saramin_detail(summary: dict[str, str], details: dict[str, str], homepage: str = "", sns: tuple[str, ...] = ()) -> str:
    summary_html = "".join(
        f'<li><strong class="tit">{html.escape(key)}</strong><p class="desc">{html.escape(value)}</p></li>'
        for key, value in summary.items()
    )
    groups = [
        f'<div class="company_details_group"><dt class="tit">{html.escape(key)}</dt>'
        f'<dd class="desc">{html.escape(value)}</dd></div>'
        for key, value in details.items()
    ]
    if homepage:
        groups.append(
            '<div class="company_details_group"><dt class="tit">홈페이지</dt>'
            f'<dd class="desc"><a href="{homepage}">{homepage}</a></dd></div>'
        )
    if sns:
        links = "".join(f'<a href="{url}">{url}</a>' for url in sns)
        groups.append(
            f'<div class="company_details_group"><dt class="tit">SNS</dt><dd class="desc">{links}</dd></div>'
        )
    return (
        '<html><body><section class="section workplace_section"><div class="section_content">'
        f'<ul class="company_summary">{summary_html}</ul><dl class="company_details">{"".join(groups)}</dl>'
        "</div></section></body></html>"
    )


def bizno_page(rows: dict[str, str], summary: str = "") -> str:
    body = "".join(f"<tr><th>{key}</th><td>{value}</td></tr>" for key, value in rows.items())
    return (
        f'<html><body><table class="table_guide01" summary="{html.escape(summary)}">{body}</table></body></html>'
    )


@dataclass
class Scenario:
    name: str
    row: dict[str, str]
    pages: dict[str, Any]
    note: str = ""
    args: dict[str, Any] = field(default_factory=dict)


def _row(number: int, name: str, **overrides: str) -> dict[str, str]:
    row = {
        "crno": f"9999{number:09d}",
        "company_name": name,
        "business_registration_number": f"000{number:07d}",
        "registered_address": "",
        "homepage": "",
        "representative": "",
        "phone_number": "",
        "fax_number": "",
        "source_industry": "",
        "source_business_overview": "",
        "source_employee_count": "",
        "source_small_company_yn": "",
    }
    row.update(overrides)
    return row


def _bizno_url(row: dict[str, str]) -> str:
    return f"{BIZNO}/article/{row['business_registration_number']}"


FILLER = "정밀 가공 부품을 설계하고 생산하는 회사입니다. 주요 고객사의 요구에 맞춘 맞춤형 부품을 공급합니다. " * 3


def _full_success() -> Scenario:
    row = _row(
        1,
        "(주)한빛정밀",
        registered_address="경기도 수원시 영통구 가상로 11",
        representative="김가온",
        phone_number="031-012-3400",
        fax_number="",
        source_industry="기타 금속 가공제품 제조업",
        source_employee_count="25",
        source_small_company_yn="Y",
    )
    home = "https://www.hanbit-precision.example/"
    return Scenario(
        "full_success",
        row,
        {
            search_url("한빛정밀"): Page(
                saramin_search(
                    {
                        "name": "한빛정밀(주)",
                        "href": "/zf_user/company-info/view?csn=001",
                        "기업주소": "경기 수원시 영통구 가상로 11",
                        "대표자명": "김가온",
                        "업종": "금속 가공제품 제조업",
                    },
                    {
                        "name": "한빛정밀공업",
                        "href": "/zf_user/company-info/view?csn=002",
                        "기업주소": "부산 사상구 없는로 1",
                        "대표자명": "박누리",
                    },
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=001": Page(
                saramin_detail(
                    {"기업형태": "중소기업", "사원수": "31명", "매출액": "52억 1,000만원"},
                    {"대표자명": "김가온", "사업내용": "CNC 정밀 가공 부품", "기업주소": "경기 수원시 영통구 가상로 11"},
                    homepage=home,
                )
            ),
            _bizno_url(row): Page(
                bizno_page(
                    {
                        "대표자명": "김가온",
                        "전화번호": "031-012-3401",
                        "팩스번호": "031-012-3402",
                        "회사이메일": "bizno@hanbit-precision.example",
                        "회사주소": "경기도 수원시 영통구 가상로 11",
                        "종 목": "CNC 가공",
                        "기업규모": "중소기업",
                    }
                )
            ),
            home: Page(
                f"""<html><head><title>한빛정밀</title></head><body>
                <nav><a href="/about">회사소개</a><a href="/product">제품소개</a></nav>
                <main><p>{FILLER}</p></main>
                <footer><p>본사 : 경기도 수원시 영통구 가상로 11</p>
                <p>대표전화 031-012-3456 | FAX 031-012-3457 | E-mail
                <a href="mailto:Sales@Hanbit-Precision.example">sales@hanbit-precision.example</a></p>
                <p>사업자등록번호 000-00-00001</p></footer></body></html>"""
            ),
        },
    )


def _homepage_from_bizno() -> Scenario:
    row = _row(2, "누리푸드 주식회사", registered_address="전라남도 여수시 가상항로 22", representative="이다온")
    home = "http://nurifood.example"
    return Scenario(
        "homepage_from_bizno",
        row,
        {
            search_url("누리푸드"): Page(
                saramin_search(
                    {
                        "name": "누리푸드(주)",
                        "href": "/zf_user/company-info/view?csn=010",
                        "주소": "전남 여수시 가상항로 22",
                        "대표자명": "이다온",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=010": Page(
                saramin_detail({"사원수": "12명"}, {"사업내용": "수산물 가공"})
            ),
            _bizno_url(row): Page(
                bizno_page({"홈페이지": f'<a href="{home}">{home}</a>', "전화번호": "061-012-1100", "업태": "제조업"})
            ),
            "http://nurifood.example/": Page(
                f"""<html><body><div>{FILLER}</div>
                <a href="https://www.instagram.com/nurifood_sample">인스타그램</a>
                <div class="footer">T. 061-012-1101 F. 061-012-1102</div></body></html>"""
            ),
        },
    )


def _contact_page_followed() -> Scenario:
    row = _row(3, "솔잎소프트", registered_address="서울특별시 강남구 가상대로 33", representative="최라온")
    home = "https://solip.example/"
    return Scenario(
        "contact_page_followed",
        row,
        {
            search_url("솔잎소프트"): Page(
                saramin_search(
                    {
                        "name": "솔잎소프트",
                        "href": "/zf_user/company-info/view?csn=020",
                        "기업주소": "서울 강남구 가상대로 33",
                        "대표자명": "최라온 외 1명",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=020": Page(
                saramin_detail({"업종": "소프트웨어 개발"}, {}, homepage=home)
            ),
            _bizno_url(row): Page(bizno_page({})),
            home: Page(
                f"""<html><body><p>{FILLER}</p>
                <a href="/contact">Contact Us</a><a href="/location">오시는 길</a><a href="/news">공지사항</a>
                <a href="https://other.example/contact">외부 문의</a></body></html>"""
            ),
            "https://solip.example/contact": Page(
                """<html><body><h2>고객센터</h2><p>문의 : 02-0101-2020</p>
                <p>이메일 help@solip.example</p></body></html>"""
            ),
            "https://solip.example/location": Page(
                "<html><body><p>주소 서울특별시 강남구 가상대로 33 솔잎빌딩 5층</p><p>팩스 02-0101-2021</p></body></html>"
            ),
        },
    )


def _no_match_with_db_values() -> Scenario:
    row = _row(
        4,
        "가람상사",
        registered_address="대구광역시 달서구 가상로 44",
        representative="정마루",
        homepage="garam-trade.example",
        phone_number="82-53-012-4400",
        fax_number="053-012-4401",
        source_industry="상품 종합 도매업",
        source_business_overview="생활용품 도매",
        source_employee_count="0",
    )
    return Scenario(
        "no_match_with_db_values",
        row,
        {
            search_url("가람상사"): Page(saramin_search()),
            _bizno_url(row): Page("<html><body>자료 없음</body></html>"),
        },
    )


def _masked_bizno() -> Scenario:
    row = _row(5, "옛터산업", registered_address="인천광역시 남동구 가상로 55", representative="한여울")
    return Scenario(
        "masked_bizno",
        row,
        {
            search_url("옛터산업"): Page(saramin_search()),
            _bizno_url(row): Page(
                bizno_page(
                    {
                        "전화번호": "032-012-5*** (※폐업자는 ***로 표시됩니다)",
                        "팩스번호": "-",
                        "회사주소": "인천광역시 남동구 가****** (폐업자는 주소 일부가 ** 표시됩니다)",
                        "대표자명": "한여울",
                        "회사이메일": "logo@2x.png",
                    }
                )
            ),
        },
    )


def _homepage_down() -> Scenario:
    row = _row(6, "바다물류", registered_address="부산광역시 강서구 가상항만로 66", representative="윤슬")
    return Scenario(
        "homepage_down",
        row,
        {
            search_url("바다물류"): Page(
                saramin_search(
                    {
                        "name": "바다물류",
                        "href": "/zf_user/company-info/view?csn=030",
                        "기업주소": "부산 강서구 가상항만로 66",
                        "대표자명": "윤슬",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=030": Page(
                saramin_detail({}, {"전화번호": "051-012-6600"}, homepage="http://bada-logis.example/")
            ),
            _bizno_url(row): Page(status=404, body="not found"),
        },
    )


def _homepage_not_found() -> Scenario:
    row = _row(7, "하늘기획", registered_address="광주광역시 북구 가상로 77", representative="서도담")
    home = "https://haneul.example/"
    return Scenario(
        "homepage_404_then_www",
        row,
        {
            search_url("하늘기획"): Page(
                saramin_search(
                    {
                        "name": "하늘기획",
                        "href": "/zf_user/company-info/view?csn=040",
                        "기업주소": "광주 북구 가상로 77",
                        "대표자명": "서도담",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=040": Page(saramin_detail({}, {}, homepage=home)),
            _bizno_url(row): Page(bizno_page({"전화번호": "062-012-7700"})),
            home: Page(status=404, body="<html><body>404</body></html>"),
            "https://www.haneul.example/": Page(
                f"<html><body><p>{FILLER}</p><p>Tel 062-012-7701 / ad@haneul.example</p></body></html>"
            ),
        },
    )


def _domain_for_sale() -> Scenario:
    row = _row(8, "달빛무역", registered_address="서울특별시 중구 가상로 88", representative="오름")
    home = "https://dalbit.example/"
    return Scenario(
        "domain_for_sale",
        row,
        {
            search_url("달빛무역"): Page(
                saramin_search(
                    {
                        "name": "달빛무역",
                        "href": "/zf_user/company-info/view?csn=050",
                        "기업주소": "서울 중구 가상로 88",
                        "대표자명": "오름",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=050": Page(saramin_detail({}, {}, homepage=home)),
            _bizno_url(row): Page(bizno_page({"전화번호": "02-0108-8800"})),
            **{
                url: Page(
                    "<html><body><h1>dalbit.example is for sale</h1><p>Contact broker@market.example</p></body></html>"
                )
                for url in (
                    home,
                    "https://www.dalbit.example/",
                    "http://dalbit.example/",
                    "http://www.dalbit.example/",
                )
            },
        },
    )


def _frameset_euckr() -> Scenario:
    row = _row(9, "소담도자기", registered_address="경기도 이천시 가상로 99", representative="강미르")
    home = "http://sodam.example/"
    return Scenario(
        "frameset_euckr",
        row,
        {
            search_url("소담도자기"): Page(
                saramin_search(
                    {
                        "name": "소담도자기",
                        "href": "/zf_user/company-info/view?csn=060",
                        "기업주소": "경기 이천시 가상로 99",
                        "대표자명": "강미르",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=060": Page(saramin_detail({}, {}, homepage=home)),
            _bizno_url(row): Page(bizno_page({})),
            home: Page(
                '<html><frameset rows="0,*"><frame src="blank.html"><frame src="/main.html" name="main"></frameset></html>'
            ),
            "http://sodam.example/main.html": Page(
                (
                    "<html><body><p>" + "생활 도자기를 빚는 공방입니다. " * 20 + "</p>"
                    "<p>전화 031-012-9900 팩스 031-012-9901 메일 clay@sodam.example</p></body></html>"
                ).encode("euc-kr"),
                content_type="text/html",
            ),
        },
    )


def _matched_by_address() -> Scenario:
    row = _row(10, "주식회사 온새미로", registered_address="충청북도 청주시 흥덕구 가상산단로 10")
    return Scenario(
        "matched_by_address",
        row,
        {
            search_url("온새미로"): Page(
                saramin_search(
                    {
                        "name": "온새미로",
                        "href": "/zf_user/company-info/view?csn=071",
                        "기업주소": "제주 서귀포시 없는로 3",
                    },
                    {
                        "name": "(주)온새미로",
                        "href": "/zf_user/company-info/view?csn=070",
                        "기업주소": "충북 청주시 흥덕구 가상산단로 10",
                    },
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=070": Page(
                saramin_detail({"중소기업": "기업형태"}, {"업종": "화장품 제조", "대표자명": "문해든"})
            ),
            _bizno_url(row): Page(bizno_page({"매출액": "없음", "주요제품": "샴푸"})),
        },
    )


def _privacy_numbers() -> Scenario:
    row = _row(11, "다솜테크", registered_address="대전광역시 유성구 가상로 111", representative="남궁별")
    home = "https://dasom.example/"
    return Scenario(
        "branches_and_privacy_numbers",
        row,
        {
            search_url("다솜테크"): Page(
                saramin_search(
                    {
                        "name": "다솜테크",
                        "href": "/zf_user/company-info/view?csn=080",
                        "기업주소": "대전 유성구 가상로 111",
                        "대표자명": "남궁별",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=080": Page(saramin_detail({}, {}, homepage=home)),
            _bizno_url(row): Page(bizno_page({})),
            home: Page(
                f"""<html><head><script type="application/ld+json">
                {{"@type":"Organization","name":"다솜테크","email":"ld@dasom.example","telephone":"042-011-1100"}}
                </script></head><body><p>{FILLER}</p>
                <table><tr><td>본사 : 대전광역시 유성구 가상로 111</td><td>TEL 042-011-1111</td><td>FAX 042-011-1112</td></tr>
                <tr><td>서울지사 : 서울특별시 금천구 가상로 5 | 전화 02-0111-1113</td></tr>
                <tr><td>영업팀 : 010-0111-1114 | 기술지원센터 : 1500-0111</td></tr></table>
                <p>개인정보 관리책임자 홍보팀 042-011-1199</p>
                <p>설립일 2001-02-03 통신판매 신고번호 제2020-대전유성-0123호</p>
                <a href="tel:+82-42-011-1115">전화걸기</a>
                <a href="https://blog.naver.com/dasom_sample">블로그</a></body></html>"""
            ),
        },
    )


def _fallback_when_homepage_value_rejected() -> Scenario:
    row = _row(12, "마루건설", registered_address="경상남도 창원시 성산구 가상로 12", representative="표한결")
    home = "https://maru.example/"
    return Scenario(
        "homepage_phone_rejected",
        row,
        {
            search_url("마루건설"): Page(
                saramin_search(
                    {
                        "name": "마루건설",
                        "href": "/zf_user/company-info/view?csn=090",
                        "기업주소": "경남 창원시 성산구 가상로 12",
                        "대표자명": "표한결",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=090": Page(
                saramin_detail({}, {"전화번호": "055-012-1200"}, homepage=home)
            ),
            _bizno_url(row): Page(bizno_page({"팩스번호": "055-012-1201"})),
            home: Page(
                f"<html><body><p>{FILLER}</p><p>전화 055-111-1111 info@maru.example</p></body></html>"
            ),
        },
        note="홈페이지의 예시 번호(1이 반복)가 걸러질 때 다음 출처의 정상 번호를 쓰는지",
    )


def _same_ceo_other_company() -> Scenario:
    row = _row(13, "미리내전자", registered_address="경기도 안산시 단원구 가상로 13", representative="김가온")
    return Scenario(
        "same_ceo_other_company",
        row,
        {
            search_url("미리내전자"): Page(
                saramin_search(
                    {
                        "name": "우듬지치킨",
                        "href": "/zf_user/company-info/view?csn=100",
                        "기업주소": "강원 춘천시 없는로 7",
                        "대표자명": "김가온",
                        "업종": "음식점업",
                    }
                )
            ),
            f"{SARAMIN}/zf_user/company-info/view?csn=100": Page(
                saramin_detail({"사원수": "3명"}, {"사업내용": "치킨 전문점", "전화번호": "033-012-1300"})
            ),
            _bizno_url(row): Page(bizno_page({})),
        },
        note="대표자명만 같고 회사명이 전혀 다른 검색 결과",
    )


def _blocked(number: int, status: int) -> Scenario:
    row = _row(number, "여우비상사", registered_address="서울특별시 마포구 가상로 14", representative="류찬솔")
    return Scenario(
        f"saramin_http_{status}",
        row,
        {
            search_url("여우비상사"): Page(status=status, body="<html><body>Access Denied</body></html>"),
            _bizno_url(row): Page(bizno_page({"전화번호": "02-0114-1400"})),
        },
        note="사람인이 요청을 거절한 경우",
    )


def _saramin_network_error() -> Scenario:
    row = _row(16, "이슬기계", registered_address="경상북도 포항시 남구 가상로 16", representative="배이든")
    return Scenario(
        "saramin_network_error",
        row,
        {
            search_url("이슬기계"): requests.ConnectTimeout("timed out"),
            _bizno_url(row): Page(bizno_page({})),
        },
    )


def scenarios() -> list[Scenario]:
    return [
        _full_success(),
        _homepage_from_bizno(),
        _contact_page_followed(),
        _no_match_with_db_values(),
        _masked_bizno(),
        _homepage_down(),
        _homepage_not_found(),
        _domain_for_sale(),
        _frameset_euckr(),
        _matched_by_address(),
        _privacy_numbers(),
        _fallback_when_homepage_value_rejected(),
        _same_ceo_other_company(),
        _blocked(14, 403),
        _blocked(15, 500),
        _saramin_network_error(),
    ]


# 홈페이지에서 뽑은 평문 → 연락처 추출 규칙 고정용 문장들.
CONTACT_TEXTS = [
    "대표전화 02-0101-1234 팩스 02-0101-1235",
    "T. 031-012-3456 / F. 031-012-3457 / E. info@sample-co.example",
    "Tel : 82-2-0101-1234 Fax : +82-2-0101-1235",
    "TEL +82 (0)51 012 3456 FAX +82 51 012 3457",
    "고객센터 1500-0123 (평일 09:00~18:00)",
    "1500-0123",
    "문의 010.0123.4567 mobile 010 0123 4568",
    "전화번호 0505-012-3456 팩스번호 0303-0123-4567",
    "사업자등록번호 000-12-34567 법인등록번호 999901-0123456",
    "통신판매업신고 제2021-서울강남-01234호",
    "설립일 2010-01-02, 2015.03.04 이전",
    "개인정보 보호책임자 홍길순 02-0101-9999 privacy@sample-co.example",
    "개인정보처리방침 대표전화 02-0101-8888",
    "본사 : 서울특별시 중구 가상로 1 (우 00001) TEL 02-0101-1000 FAX 02-0101-1001",
    "본사 : 서울특별시 중구 가상로 1 전화 02-0101-1000 | 부산지사 : 부산광역시 강서구 가상로 2 전화 051-012-2000 | 제2공장 : 충남 아산시 가상면 가상리 3 팩스 041-012-3000",
    "영업팀 : 02-0101-1100 기술연구소 : 042-012-1200 품질관리팀 02-0101-1300",
    "FAX 전화 02-0101-7777",
    "팩스: 02-0101-7778, 대표번호: 02-0101-7779",
    "test@sample-co.example admin@sample-co.example hello@example.com sales@sample-co.example",
    "logo@2x.png banner@3x.jpg contact@sample-co.example.",
    "Copyright 2020 sample-co. All rights reserved. 02-0101-6666",
    "면허번호 02-0101-5555 자본금 10억",
    "전화 02-000-0000 팩스 000-0000-0000",
    "전화 010-1234-1234 / 02-1234-5678 / 02-123-1234",
    "Tel. 063) 012-3456 Fax. 063)012-3457",
    "연락처 0310123456 팩스 0310123457",
    "주소 경기도 성남시 분당구 가상로 10 가상타워 3층 Tel 031-012-1111 Fax 031-012-1112 Email a.b+c@sample-co.example",
    "계좌번호 110-0123-456789 예금주 샘플",
    "ARS 080-012-3456 인터넷전화 070-0123-4567",
    "해외 +1-202-555-0123 일본 +81-3-0123-4567",
    "국제 0082-2-0101-1234 번호",
    "Contact 82-1500-0123",
    "",
    "연락처가 없는 문장입니다.",
]
