-- [원리] GRANT 는 계정이 할 수 있는 일을 정한다. 여기 없는 일(삭제, 구조 변경)은 모두 거절된다
-- [원리] UPDATE (열, ...) 처럼 열을 적으면 그 열만 고칠 수 있다(열 단위 권한)
-- [이유] 기록 테이블에 UPDATE 를 주지 않아야 나중에 몰래 고칠 수 없는 증거가 된다
-- [이유] 주인(사용자_번호·대화_번호)과 식별자 열을 고칠 수 없어야 프로그램 실수로도 다른 사용자에게 자료가 넘어가지 않는다
-- [로컬 전용 / 관리자(root)로 실행] 100·110 스키마를 만든 뒤 실행한다. 최소 권한만 부여한다(DELETE·DDL 없음).
-- 클라우드에서는 DB 이름과 계정 호스트를 제공된 값으로 바꾼 별도 파일을 쓴다.

-- 다시 실행해도 예전 권한이 남지 않도록 먼저 모두 회수한다(접속 권한 USAGE 는 남는다)
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'ahrl_dev_user'@'127.0.0.1';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'ahrl_research_user'@'127.0.0.1';

-- 개발팀: 모두 기록 테이블
GRANT SELECT, INSERT ON `역사연구실_개발`.* TO 'ahrl_dev_user'@'127.0.0.1';

-- 연구팀: 상태 테이블(정해진 열만 수정)
-- 연구_사용자: 토큰·복구 코드 교체, 폐기, 모델 선택, 접속 시각
GRANT SELECT, INSERT, UPDATE (`토큰_해시`, `복구코드_해시`, `토큰_발급시각`, `복구시각`, `상태`, `폐기시각`, `모델_설정`, `마지막접속시각`)
  ON `역사연구실_연구`.`연구_사용자` TO 'ahrl_research_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE (`제목`, `상태`)
  ON `역사연구실_연구`.`연구_대화` TO 'ahrl_research_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE (`단계`, `상태`, `상태_버전`, `마지막_기록순번`, `모델_호출수`, `누적_입력토큰`, `누적_출력토큰`,
  `누적_비용_달러`, `재시도_횟수`, `오류_코드`, `오류_내용`, `시작시각`, `생존신호_시각`, `종료시각`)
  ON `역사연구실_연구`.`연구_실행` TO 'ahrl_research_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE (`접근_수준`, `이용조건`, `이용조건_확인시각`, `발췌`, `열람시각`)
  ON `역사연구실_연구`.`연구_자료접근` TO 'ahrl_research_user'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE (`상태`, `검증_상태`, `검증_메모`)
  ON `역사연구실_연구`.`연구_지식` TO 'ahrl_research_user'@'127.0.0.1';
-- 연구팀: 기록 테이블(공개 서지 포함)
GRANT SELECT, INSERT ON `역사연구실_연구`.`연구_출처` TO 'ahrl_research_user'@'127.0.0.1';
GRANT SELECT, INSERT ON `역사연구실_연구`.`연구_기록` TO 'ahrl_research_user'@'127.0.0.1';
GRANT SELECT, INSERT ON `역사연구실_연구`.`연구_보고서` TO 'ahrl_research_user'@'127.0.0.1';
GRANT SELECT, INSERT ON `역사연구실_연구`.`연구_보고서_출처` TO 'ahrl_research_user'@'127.0.0.1';

FLUSH PRIVILEGES;
