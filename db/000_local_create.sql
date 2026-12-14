-- [처리 순서] 000 DB 만들기 -> 100·110 테이블 만들기 -> 900 권한 주기 (scripts/setup_local_db.py 가 순서대로 실행)
-- [이유] 개발팀과 연구팀 DB를 나눠 한쪽 계정이 유출돼도 다른 쪽은 보이지 않게 한다
-- utf8mb4 는 한글과 모든 문자를 저장하는 문자 집합이다
-- [로컬 전용 / 관리자 계정으로 실행] 전용 DB를 만든다. 수업용 DB는 건드리지 않는다.
-- 계정(비밀번호 포함)은 이 파일이 아니라 scripts/setup_local_db.py 가 숨김 입력으로 만든다.

CREATE DATABASE IF NOT EXISTS `역사연구실_개발`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE IF NOT EXISTS `역사연구실_연구`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
