-- [Layerbase 전용 / 관리자 계정으로 DBeaver 에서 실행] 900_local_grants.sql 과 같은 최소 권한을 클라우드 계정에 준다.
-- [B안] 무료 플랜은 Layerbase 가 만든 기본 DB만 백업·이전·복원 대상이라, 기본 DB(ai_historical_research_lab) 하나에
--       개발팀 3표와 연구팀 9표를 함께 둔다(로컬은 DB 2개 그대로). 그래서 권한은 DB 단위가 아니라 표·열 단위로만 준다.
-- [차이] 계정 호스트는 '%'(인터넷 어디서나, 대신 REQUIRE SSL·긴 비밀번호).
-- [순서] 기본 DB에 100·110 스키마 적용 → 앱 계정 생성(비밀번호 해시, 안내문 참고) → 이 파일 실행.
-- 비밀번호는 이 파일에 넣지 않는다.

-- 다시 실행해도 예전 권한이 남지 않도록 먼저 모두 회수한다(접속 권한 USAGE 는 남는다)
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'ahrl_dev_user'@'%';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'ahrl_research_user'@'%';

-- 개발팀: 모두 기록 테이블. 같은 DB에 연구팀 표가 있으므로 DB 단위(.*)가 아니라 표 3개에만 준다
GRANT SELECT, INSERT ON `ai_historical_research_lab`.`개발_대화` TO 'ahrl_dev_user'@'%';
GRANT SELECT, INSERT ON `ai_historical_research_lab`.`개발_메시지` TO 'ahrl_dev_user'@'%';
GRANT SELECT, INSERT ON `ai_historical_research_lab`.`개발_기록` TO 'ahrl_dev_user'@'%';

-- 연구팀: 상태 테이블(정해진 열만 수정)
-- 연구_사용자: 토큰·복구 코드 교체, 폐기, 모델 선택, 접속 시각
GRANT SELECT, INSERT, UPDATE (`토큰_해시`, `복구코드_해시`, `토큰_발급시각`, `복구시각`, `상태`, `폐기시각`, `모델_설정`, `마지막접속시각`)
  ON `ai_historical_research_lab`.`연구_사용자` TO 'ahrl_research_user'@'%';
GRANT SELECT, INSERT, UPDATE (`제목`, `상태`)
  ON `ai_historical_research_lab`.`연구_대화` TO 'ahrl_research_user'@'%';
GRANT SELECT, INSERT, UPDATE (`단계`, `상태`, `상태_버전`, `마지막_기록순번`, `모델_호출수`, `누적_입력토큰`, `누적_출력토큰`,
  `누적_비용_달러`, `재시도_횟수`, `오류_코드`, `오류_내용`, `시작시각`, `생존신호_시각`, `종료시각`)
  ON `ai_historical_research_lab`.`연구_실행` TO 'ahrl_research_user'@'%';
GRANT SELECT, INSERT, UPDATE (`접근_수준`, `이용조건`, `이용조건_확인시각`, `발췌`, `열람시각`)
  ON `ai_historical_research_lab`.`연구_자료접근` TO 'ahrl_research_user'@'%';
GRANT SELECT, INSERT, UPDATE (`상태`, `검증_상태`, `검증_메모`)
  ON `ai_historical_research_lab`.`연구_지식` TO 'ahrl_research_user'@'%';
-- 연구팀: 기록 테이블(공개 서지 포함)
GRANT SELECT, INSERT ON `ai_historical_research_lab`.`연구_출처` TO 'ahrl_research_user'@'%';
GRANT SELECT, INSERT ON `ai_historical_research_lab`.`연구_기록` TO 'ahrl_research_user'@'%';
GRANT SELECT, INSERT ON `ai_historical_research_lab`.`연구_보고서` TO 'ahrl_research_user'@'%';
GRANT SELECT, INSERT ON `ai_historical_research_lab`.`연구_보고서_출처` TO 'ahrl_research_user'@'%';

-- GRANT 는 즉시 적용되므로 FLUSH PRIVILEGES 는 쓰지 않는다(관리형 DB에서 RELOAD 권한이 없을 수 있다)
