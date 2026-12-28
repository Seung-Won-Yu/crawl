"""지역·업종·규모 판정 — 목록 필터의 정확도를 좌우하는 규칙."""
from __future__ import annotations

import unittest

from dashboard import classify

ADDRESSES = {
    "서울 강남구 표본로 1": ("서울특별시", "강남구"),
    "서울특별시 중랑구 표본로 1": ("서울특별시", "중랑구"),
    "부산광역시강서구명지동 1": ("부산광역시", "강서구"),
    "부산광역시 강서구 명지동": ("부산광역시", "강서구"),
    "인천광역시남동구표본동": ("인천광역시", "남동구"),
    "대구 달서구 1": ("대구광역시", "달서구"),
    "경기도 고양시 일산동구 표본로": ("경기도", "고양시"),
    "경기 남양주시 표본읍": ("경기도", "남양주시"),
    "경남 창원시마산합포구 1": ("경상남도", "창원시"),
    "강원도 고성군 표본면": ("강원특별자치도", "고성군"),
    "세종특별자치시 한솔동 1": ("세종특별자치시", "한솔동"),
    "제주도 서귀포시 1": ("제주특별자치도", "서귀포시"),
    "(서울) 중구 표본로": ("서울특별시", "중구"),
    "표본로 1": ("미확인", ""),
    "": ("", ""),
}

INDUSTRIES = {
    # 앞 낱말만 보면 틀리는 것
    "기계장비 및 관련 물품 도매업": "도소매/유통",
    "전자상거래 소매업": "도소매/유통",
    "농산물 도매업": "도소매/유통",
    "음식료품 및 담배 도매업": "도소매/유통",
    "통신판매업": "도소매/유통",
    "건축설계 및 관련 서비스업": "전문/과학/기술",
    "토목 엔지니어링 서비스업": "전문/과학/기술",
    "전기공사업": "건설업",
    "콘크리트 및 철근 공사업": "건설업",
    "자동차 종합 수리업": "협회/수리/개인서비스",
    "부동산 중개업": "부동산",
    "농업회사 경영 컨설팅업": "전문/과학/기술",
    # 원래도 맞던 것
    "응용 소프트웨어 개발 및 공급업": "정보통신/소프트웨어",
    "컴퓨터 프로그래밍 서비스업": "정보통신/소프트웨어",
    "주거용 건물 개발 및 공급업": "부동산",
    "그 외 기타 전자 부품 제조업": "제조업",
    "자동차용 신품 부품 제조업": "제조업",
    "전기, 가스, 증기 및 공기 조절 공급업": "전기/가스/에너지",
    "태양력 발전업": "전기/가스/에너지",
    "폐기물 수집 및 운반업": "수도/환경/폐기물",
    "아파트 건설업": "건설업",
    "일반 화물자동차 운송업": "운수/물류",
    "한식 일반 음식점업": "숙박/음식점",
    "인력공급업": "사업시설/지원",
    "일반 교과 학원": "교육",
    "치과 의원": "보건/사회복지",
    "작물 재배업": "농림어업",
    "그 밖의 업": "기타",
}


class ClassifyTest(unittest.TestCase):
    def test_address(self) -> None:
        for address, expected in ADDRESSES.items():
            with self.subTest(address=address):
                self.assertEqual(expected, classify.split_address(address))

    def test_unlisted_district_is_blank(self) -> None:
        self.assertEqual("", classify.district_of("서울 없는구 표본로"))
        self.assertEqual("강서구", classify.district_of("부산광역시강서구명지동"))

    def test_industry(self) -> None:
        for name, expected in INDUSTRIES.items():
            with self.subTest(name=name):
                self.assertEqual(expected, classify.industry_group(name))

    def test_overview_is_used_only_when_industry_says_nothing(self) -> None:
        self.assertEqual("제조업", classify.industry_group("", "전자부품 제조, 도매"))
        self.assertEqual("제조업", classify.industry_group("전자부품 제조업", "부동산 임대"))
        self.assertEqual("미확인", classify.industry_group("", ""))

    def test_scale_and_employees(self) -> None:
        self.assertEqual("중소기업", classify.scale_group("중소기업, 비상장"))
        self.assertEqual("", classify.scale_group("-"))
        self.assertEqual(22404, classify.employee_count_of("22,404 명"))
        self.assertEqual(
            ["unknown", "unknown", "1-9", "10-49", "300+"],
            [classify.employee_band(count) for count in (None, 0, 9, 10, 300)],
        )


if __name__ == "__main__":
    unittest.main()
