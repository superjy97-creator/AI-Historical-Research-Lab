-- [흐름] 사용자 -> 대화 -> 연구 실행 -> 기록(발언·검색·승인) -> 보고서 -> 보고서의 인용 출처. 지식은 같은 사용자의 다음 연구가 다시 읽는다
-- [원리] FOREIGN KEY 는 없는 대상을 가리키지 못하게 하고, CHECK 는 조건에 어긋난 행을 거절하며, UNIQUE 는 중복을 거절한다
-- [원리] 여러 열을 묶은 FOREIGN KEY(복합 FK)는 "이 대화의 주인이 이 사용자"처럼 두 값이 함께 맞아야 저장을 허용한다
-- [이유] 프로그램에 실수가 있어도 DB가 마지막으로 잘못된 승인, 중복, 다른 사용자 자료와의 연결을 막는다
-- 연구팀 DB 스키마 v1.2 (DB 이름 미지정: 실행 전에 대상 DB를 선택한다. 로컬 역사연구실_연구, 클라우드는 제공된 DB)
-- 기록 테이블: `연구_출처`, `연구_기록`, `연구_보고서`, `연구_보고서_출처`
-- 상태 테이블: `연구_사용자`, `연구_대화`, `연구_실행`, `연구_자료접근`, `연구_지식`(앱은 정해진 열만 고칠 수 있다, 900 권한 파일)
-- 소유: 대화가 사용자를 가리키고, 실행·기록·보고서는 대화를 따라 소유가 정해진다. 지식·자료접근은 사용자를 직접 가리킨다.
-- 시각: 접속 때 세션 시간대를 UTC로 맞춘다(backend/db.py).

-- 연구_사용자: 연구실 이용자. 토큰과 복구 코드는 원문 없이 해시만 저장한다(API 키는 어디에도 저장하지 않는다)
CREATE TABLE `연구_사용자` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `고유식별자` CHAR(36) NOT NULL COMMENT '화면과 API에 내보내는 추측 어려운 식별값(승인자 기록에도 사용)',
  `표시이름` VARCHAR(50) NULL COMMENT '화면에 보이는 이름(선택)',
  `토큰_해시` CHAR(64) NOT NULL COMMENT '인증 토큰의 HMAC-SHA256 값(원문 미저장)',
  `복구코드_해시` CHAR(64) NOT NULL COMMENT '복구 코드의 HMAC-SHA256 값(원문 미저장)',
  `토큰_발급시각` DATETIME(6) NOT NULL COMMENT '현재 토큰을 발급·교체한 시각(UTC)',
  `복구시각` DATETIME(6) NULL COMMENT '마지막으로 복구 코드로 교체한 시각(복구 남용 판단)',
  `상태` ENUM('active','revoked') NOT NULL DEFAULT 'active' COMMENT '사용 중, 폐기(부활 없음)',
  `발급_IP_해시` CHAR(64) NULL COMMENT '신뢰 경로로 얻은 IP의 HMAC 값(원 IP 미저장, 남용 방지 보조)',
  `모델_설정` JSON NULL COMMENT '공급사별 선택 모델 ID(키 저장 금지)',
  `마지막접속시각` DATETIME(6) NULL COMMENT '마지막으로 인증에 성공한 시각',
  `폐기시각` DATETIME(6) NULL COMMENT '폐기한 시각',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  `수정시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '마지막으로 고친 시각',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_연구사용자_식별자` (`고유식별자`),
  UNIQUE KEY `유일_연구사용자_토큰` (`토큰_해시`),
  UNIQUE KEY `유일_연구사용자_복구코드` (`복구코드_해시`),
  KEY `색인_연구사용자_발급IP` (`발급_IP_해시`, `생성시각`),
  KEY `색인_연구사용자_생성` (`생성시각`),
  -- 폐기한 사용자는 폐기 시각이 있어야 한다
  CONSTRAINT `검사_사용자_폐기` CHECK (`상태` <> 'revoked' OR `폐기시각` IS NOT NULL),
  -- 토큰과 복구 코드가 같은 값이면 한쪽이 새어도 둘 다 뚫리므로 거절한다
  CONSTRAINT `검사_사용자_비밀분리` CHECK (`토큰_해시` <> `복구코드_해시`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='연구실 이용자(토큰·복구 코드는 해시만)';

-- 연구_대화: 사용자의 연구 채팅방. 소유의 뿌리
CREATE TABLE `연구_대화` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `사용자_번호` BIGINT UNSIGNED NOT NULL COMMENT '대화의 주인(앱은 바꿀 수 없다)',
  `고유식별자` CHAR(36) NOT NULL COMMENT '화면과 API에 내보내는 추측 어려운 식별값',
  `제목` VARCHAR(200) NOT NULL COMMENT '사람이 알아보는 제목',
  `상태` ENUM('active','archived') NOT NULL DEFAULT 'active' COMMENT '현재 상태',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  `수정시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '마지막으로 고친 시각',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_연구대화_식별자` (`고유식별자`),
  -- 연구_지식의 복합 FK가 (대화, 주인) 짝을 가리킬 수 있게 한다
  UNIQUE KEY `유일_연구대화_소유` (`번호`, `사용자_번호`),
  KEY `색인_연구대화_사용자` (`사용자_번호`, `상태`, `수정시각`),
  CONSTRAINT `참조_연구대화_사용자` FOREIGN KEY (`사용자_번호`) REFERENCES `연구_사용자` (`번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='사용자의 연구 채팅방(소유의 뿌리)';

-- 연구_실행: 질문 하나를 연구하는 한 번의 실행과 현재 상태
CREATE TABLE `연구_실행` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `고유식별자` CHAR(36) NOT NULL COMMENT '화면과 API에 내보내는 추측 어려운 식별값',
  `대화_번호` BIGINT UNSIGNED NOT NULL COMMENT '이 행이 속한 대화의 번호',
  `연구질문` TEXT NOT NULL COMMENT '사용자가 던진 연구 질문',
  `단계` VARCHAR(40) NOT NULL DEFAULT 'planning' COMMENT '연구의 어느 단계인지',
  `상태` ENUM('queued','running','waiting_hitl','succeeded','failed','cancelled') NOT NULL DEFAULT 'queued' COMMENT '현재 상태',
  `상태_버전` INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '상태가 바뀔 때마다 1씩 증가(동시 수정 방지)',
  `마지막_기록순번` INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '연구 기록에 마지막으로 발급한 순번',
  `중복방지_키` VARCHAR(64) NOT NULL COMMENT '같은 요청이 두 번 와도 한 번만 처리하는 키(대화 안에서 유일)',
  -- 사용량 집계(상한 없음, 기록·표시용). 호출마다 같은 트랜잭션에서 더한다.
  `모델_호출수` INT UNSIGNED NOT NULL DEFAULT 0 COMMENT 'AI를 호출한 누적 횟수(기록용, 상한 아님)',
  `누적_입력토큰` BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '입력 토큰 합계',
  `누적_출력토큰` BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '출력 토큰 합계',
  `누적_비용_달러` DECIMAL(14,6) NOT NULL DEFAULT 0 COMMENT '비용 합계(기록용, 상한 아님)',
  `재시도_횟수` INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '다시 실행한 횟수',
  `오류_코드` VARCHAR(60) NULL COMMENT '오류 분류 코드',
  `오류_내용` VARCHAR(500) NULL COMMENT '화면에 보여 줄 오류 설명(비밀값 금지)',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  `시작시각` DATETIME(6) NULL COMMENT '시작한 시각(UTC)',
  `생존신호_시각` DATETIME(6) NULL COMMENT '실행 중임을 알린 마지막 시각(멈춤 감지)',
  `종료시각` DATETIME(6) NULL COMMENT '끝난 시각',
  `수정시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '마지막으로 고친 시각',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_연구실행_식별자` (`고유식별자`),
  -- 소유는 대화를 따라 정해지므로 사용자 열을 따로 두지 않는다(중복 저장 제거, 사용자 결정 12/12).
  -- 중복방지 키는 대화 안에서 유일하다. 대화는 한 사용자의 것이라 다른 사용자와 키가 겹쳐도 충돌하지 않는다
  UNIQUE KEY `유일_연구실행_중복방지` (`대화_번호`, `중복방지_키`),
  -- 연구_지식의 복합 FK가 (실행, 대화) 짝을 가리킬 수 있게 한다
  UNIQUE KEY `유일_연구실행_대화` (`번호`, `대화_번호`),
  KEY `색인_연구실행_대화` (`대화_번호`, `생성시각`),
  KEY `색인_연구실행_상태` (`상태`, `생존신호_시각`),
  CONSTRAINT `참조_연구실행_대화` FOREIGN KEY (`대화_번호`) REFERENCES `연구_대화` (`번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='질문 하나를 연구하는 한 번의 실행과 현재 상태';

-- 연구_출처: 공개 서지정보만. 모든 사용자가 함께 쓴다(사용자별 접근·발췌는 연구_자료접근)
-- 저장 규칙: 일반 INSERT 후 중복 오류(1062)만 받아 기존 행을 다시 조회한다. INSERT IGNORE 는 다른 오류까지 숨겨 쓰지 않는다
CREATE TABLE `연구_출처` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `제공처` VARCHAR(40) NOT NULL COMMENT '자료를 가져온 서비스',
  `외부_식별자` VARCHAR(200) NOT NULL COMMENT '제공처에서 쓰는 자료 번호',
  `주소` VARCHAR(1000) NULL COMMENT '자료의 웹 주소',
  `제목` VARCHAR(500) NOT NULL COMMENT '사람이 알아보는 제목',
  `저자` VARCHAR(300) NULL COMMENT '지은이',
  `발행연도` SMALLINT NULL COMMENT '발행한 해',
  `언어` VARCHAR(20) NULL COMMENT '자료의 언어',
  `출처_유형` VARCHAR(40) NOT NULL COMMENT '사료, 논문, 사전 등',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_연구출처_외부식별` (`제공처`, `외부_식별자`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='공개 서지정보. 모든 사용자가 함께 재사용';

-- 연구_자료접근: 사용자마다 따로 두는 자료 접근 수준·이용조건·발췌(현재 상태라 정해진 열만 고칠 수 있다)
-- 처음 쓴 연구는 연구_기록의 출처 이벤트로 추적한다
CREATE TABLE `연구_자료접근` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `사용자_번호` BIGINT UNSIGNED NOT NULL COMMENT '이 접근 기록의 주인',
  `출처_번호` BIGINT UNSIGNED NOT NULL COMMENT '어느 공개 서지에 대한 접근인지',
  `접근_수준` ENUM('metadata','abstract','fulltext','restricted') NOT NULL DEFAULT 'metadata' COMMENT '서지만, 초록, 원문, 제한 중 어디까지 읽었는지',
  `이용조건` VARCHAR(500) NULL COMMENT '자료 이용 허락 조건',
  `이용조건_확인시각` DATETIME(6) NULL COMMENT '이용조건을 확인한 시각',
  `발췌` MEDIUMTEXT NULL COMMENT '허용된 범위의 일부 내용',
  `열람시각` DATETIME(6) NULL COMMENT '내용을 가져온 시각',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  `수정시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '마지막으로 고친 시각',
  PRIMARY KEY (`번호`),
  -- 한 사용자는 한 출처에 접근 기록 하나만 갖고, 접근이 늘면 그 행을 고친다
  UNIQUE KEY `유일_자료접근_사용자출처` (`사용자_번호`, `출처_번호`),
  KEY `색인_자료접근_출처` (`출처_번호`),
  CONSTRAINT `참조_자료접근_사용자` FOREIGN KEY (`사용자_번호`) REFERENCES `연구_사용자` (`번호`),
  CONSTRAINT `참조_자료접근_출처` FOREIGN KEY (`출처_번호`) REFERENCES `연구_출처` (`번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='사용자별 자료 접근 수준·이용조건·발췌';

-- 연구 단계 기록. 출처가 어느 연구에서 쓰였는지는 출처_번호를 가진 이벤트(search·source_use·source_critique)로 추적한다.
-- HITL: 요청·결정에는 요청_식별자가 필수이고, 결정은 같은 연구의 요청 행을 가리키며 요청의 키·대상 단계·대상 버전과 일치해야 한다.
-- 연구_기록: 연구 중 일어난 모든 일(발언, 검색, 승인, 비용)
CREATE TABLE `연구_기록` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `실행_번호` BIGINT UNSIGNED NOT NULL COMMENT '어느 연구 실행인지',
  `순번` INT UNSIGNED NOT NULL COMMENT '같은 묶음 안에서의 차례(중복 불가)',
  `기록_종류` ENUM('stage_change','agent_message','search','source_use','source_critique',
                  'hitl_request','hitl_decision','error','cost') NOT NULL COMMENT '기록의 분류',
  `행위자` VARCHAR(40) NOT NULL COMMENT '누가 한 일인지',
  `단계` VARCHAR(40) NULL COMMENT '연구의 어느 단계인지',
  `출처_번호` BIGINT UNSIGNED NULL COMMENT '관련 출처(연구별 출처 추적에 사용)',
  `요청_식별자` VARCHAR(64) NULL COMMENT '승인 요청과 결정을 짝짓는 키',
  `승인요청_번호` BIGINT UNSIGNED NULL COMMENT '이 결정이 답하는 요청 기록의 번호',
  `대상_단계` VARCHAR(40) NULL COMMENT '승인 대상이 된 단계',
  `대상_버전` INT UNSIGNED NULL COMMENT '승인 대상이 된 상태 버전',
  `결정` ENUM('approved','needs_revision','rejected') NULL COMMENT '승인, 보완 요청, 거절',
  `승인자` VARCHAR(80) NULL COMMENT '결정한 사용자의 고유식별자(앱이 실행 주인과 일치 확인)',
  `내용` MEDIUMTEXT NULL COMMENT '본문',
  `부가정보` JSON NULL COMMENT '종류마다 다른 추가 정보(JSON)',
  `모델` VARCHAR(80) NULL COMMENT '사용한 AI 모델',
  `입력토큰` INT UNSIGNED NULL COMMENT '이번 호출의 입력 토큰',
  `출력토큰` INT UNSIGNED NULL COMMENT '이번 호출의 출력 토큰',
  `비용_달러` DECIMAL(12,6) NULL COMMENT '이번 호출의 비용',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  PRIMARY KEY (`번호`),
  -- 같은 연구에서 순번과 승인 요청 키가 겹치지 않게 한다. 승인 버튼을 두 번 눌러도 결정은 한 건만 저장된다
  UNIQUE KEY `유일_연구기록_순번` (`실행_번호`, `순번`),
  UNIQUE KEY `유일_연구기록_요청` (`실행_번호`, `기록_종류`, `요청_식별자`),
  UNIQUE KEY `유일_연구기록_승인대상` (`실행_번호`, `번호`, `요청_식별자`, `대상_단계`, `대상_버전`),
  KEY `색인_연구기록_출처` (`출처_번호`),
  KEY `색인_연구기록_시각` (`생성시각`),
  CONSTRAINT `참조_연구기록_실행` FOREIGN KEY (`실행_번호`) REFERENCES `연구_실행` (`번호`),
  CONSTRAINT `참조_연구기록_출처` FOREIGN KEY (`출처_번호`) REFERENCES `연구_출처` (`번호`),
  -- 승인 결정은 같은 연구의 요청 행을 가리켜야 하고 요청 키, 대상 단계, 대상 버전이 모두 같아야 한다
  CONSTRAINT `참조_연구기록_승인요청` FOREIGN KEY (`실행_번호`, `승인요청_번호`, `요청_식별자`, `대상_단계`, `대상_버전`)
    REFERENCES `연구_기록` (`실행_번호`, `번호`, `요청_식별자`, `대상_단계`, `대상_버전`),
  -- 승인 요청과 결정에는 식별자와 대상이 반드시 있어야 한다
  CONSTRAINT `검사_승인필수값` CHECK (`기록_종류` NOT IN ('hitl_request','hitl_decision')
    OR (`요청_식별자` IS NOT NULL AND `대상_단계` IS NOT NULL AND `대상_버전` IS NOT NULL)),
  -- 승인용 열은 승인 요청과 결정만 채울 수 있다. 일반 기록을 요청처럼 꾸며 승인받는 위조를 막는다
  CONSTRAINT `검사_일반기록` CHECK (`기록_종류` IN ('hitl_request','hitl_decision')
    OR (`요청_식별자` IS NULL AND `대상_단계` IS NULL AND `대상_버전` IS NULL AND `승인요청_번호` IS NULL
    AND `결정` IS NULL AND `승인자` IS NULL)),
  CONSTRAINT `검사_승인요청` CHECK (`기록_종류` <> 'hitl_request' OR `승인요청_번호` IS NULL),
  CONSTRAINT `검사_승인결정` CHECK (`기록_종류` <> 'hitl_decision'
    OR (`승인요청_번호` IS NOT NULL AND `결정` IS NOT NULL AND `승인자` IS NOT NULL)),
  -- 출처를 사용하거나 비판한 기록에는 출처 번호가 필수다. 이것으로 연구별 출처를 추적한다
  CONSTRAINT `검사_출처기록` CHECK (`기록_종류` NOT IN ('source_use','source_critique')
    OR `출처_번호` IS NOT NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='연구 중 일어난 모든 일(발언, 검색, 승인, 비용)';

-- 연구_보고서: 연구 결과 보고서의 각 판
CREATE TABLE `연구_보고서` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `고유식별자` CHAR(36) NOT NULL COMMENT '화면과 API에 내보내는 추측 어려운 식별값',
  `실행_번호` BIGINT UNSIGNED NOT NULL COMMENT '어느 연구 실행인지',
  `판번호` INT UNSIGNED NOT NULL COMMENT '보고서의 몇 번째 판인지',
  `제목` VARCHAR(300) NOT NULL COMMENT '사람이 알아보는 제목',
  `본문` MEDIUMTEXT NOT NULL COMMENT '마크다운 보고서 본문',
  `상태` ENUM('draft','final') NOT NULL DEFAULT 'draft' COMMENT '현재 상태',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_연구보고서_식별자` (`고유식별자`),
  UNIQUE KEY `유일_연구보고서_판번호` (`실행_번호`, `판번호`),
  CONSTRAINT `참조_연구보고서_실행` FOREIGN KEY (`실행_번호`) REFERENCES `연구_실행` (`번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='연구 결과 보고서의 각 판';

-- 연구_보고서_출처: 보고서의 어느 인용이 어느 출처인지
-- 인용시_접근수준은 저장하는 트랜잭션 안에서 앱이 보고서 주인의 연구_자료접근 행을 확인해 복사한다(DB 연쇄 FK 대신 앱 검사·교차 시험)
CREATE TABLE `연구_보고서_출처` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `보고서_번호` BIGINT UNSIGNED NOT NULL COMMENT '어느 보고서의 인용인지',
  `출처_번호` BIGINT UNSIGNED NOT NULL COMMENT '관련 출처(연구별 출처 추적에 사용)',
  `인용_표시` VARCHAR(40) NOT NULL COMMENT '본문에 쓰는 인용 표시',
  `인용_위치` VARCHAR(200) NULL COMMENT '쪽수나 절',
  `검증_결과` ENUM('verified','unverified','inaccessible') NOT NULL COMMENT '인용 대조 결과',
  `인용시_접근수준` ENUM('metadata','abstract','fulltext','restricted') NOT NULL COMMENT '인용할 당시의 접근 수준 사본',
  `검증_메모` VARCHAR(1000) NULL COMMENT '인용 대조 근거',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_보고서출처_인용표시` (`보고서_번호`, `인용_표시`),
  KEY `색인_보고서출처_출처` (`출처_번호`),
  CONSTRAINT `참조_보고서출처_보고서` FOREIGN KEY (`보고서_번호`) REFERENCES `연구_보고서` (`번호`),
  CONSTRAINT `참조_보고서출처_출처` FOREIGN KEY (`출처_번호`) REFERENCES `연구_출처` (`번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='보고서의 어느 인용이 어느 출처인지';

-- 연구_지식: 같은 사용자의 다음 연구에 다시 쓰는 발견과 검색 경험
-- 재활용은 검증_상태='verified' 이고 상태='active' 인 행만, 조회에는 항상 사용자_번호 조건을 붙인다
CREATE TABLE `연구_지식` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `사용자_번호` BIGINT UNSIGNED NOT NULL COMMENT '지식의 주인(앱은 바꿀 수 없다)',
  `대화_번호` BIGINT UNSIGNED NULL COMMENT '이 행이 속한 대화의 번호(주인의 대화만)',
  `실행_번호` BIGINT UNSIGNED NULL COMMENT '어느 연구 실행인지(그 대화의 실행만)',
  `출처_번호` BIGINT UNSIGNED NULL COMMENT '관련 공개 출처',
  `근거_기록_번호` BIGINT UNSIGNED NULL COMMENT '근거가 된 연구 기록(그 실행의 기록만)',
  `지식_종류` ENUM('finding','search_experience','note') NOT NULL COMMENT '발견, 검색 경험, 메모',
  `주제` VARCHAR(200) NOT NULL COMMENT '지식의 주제',
  `핵심어` VARCHAR(500) NULL COMMENT '검색에 쓰는 낱말',
  `내용` MEDIUMTEXT NOT NULL COMMENT '본문',
  `제공처` VARCHAR(40) NULL COMMENT '자료를 가져온 서비스',
  `검색어` VARCHAR(500) NULL COMMENT '실제로 사용한 검색어',
  `전략_버전` VARCHAR(40) NULL COMMENT '검색 방식의 판',
  `성패` ENUM('success','failure') NULL COMMENT '검색이 성공했는지',
  `검증_상태` ENUM('unverified','verified','rejected') NOT NULL DEFAULT 'unverified' COMMENT '재활용해도 되는지 검증한 결과',
  `검증_메모` VARCHAR(1000) NULL COMMENT '검증 근거 설명',
  `메타정보` JSON NULL COMMENT '추가 정보(JSON)',
  `상태` ENUM('active','superseded') NOT NULL DEFAULT 'active' COMMENT '현재 상태',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  `수정시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '마지막으로 고친 시각',
  PRIMARY KEY (`번호`),
  KEY `색인_연구지식_사용자` (`사용자_번호`, `지식_종류`, `상태`, `생성시각`),
  KEY `색인_연구지식_주제` (`사용자_번호`, `주제`),
  CONSTRAINT `참조_연구지식_사용자` FOREIGN KEY (`사용자_번호`) REFERENCES `연구_사용자` (`번호`),
  -- 대화는 지식 주인의 대화여야 한다
  CONSTRAINT `참조_연구지식_대화` FOREIGN KEY (`대화_번호`, `사용자_번호`) REFERENCES `연구_대화` (`번호`, `사용자_번호`),
  -- 실행은 그 대화의 실행이어야 한다(대화가 주인의 것이므로 실행도 주인의 것이 된다)
  CONSTRAINT `참조_연구지식_실행` FOREIGN KEY (`실행_번호`, `대화_번호`) REFERENCES `연구_실행` (`번호`, `대화_번호`),
  -- 근거 기록은 그 실행의 기록이어야 한다(연구_기록의 기존 UNIQUE 앞부분 색인을 쓴다)
  CONSTRAINT `참조_연구지식_근거` FOREIGN KEY (`실행_번호`, `근거_기록_번호`) REFERENCES `연구_기록` (`실행_번호`, `번호`),
  CONSTRAINT `참조_연구지식_출처` FOREIGN KEY (`출처_번호`) REFERENCES `연구_출처` (`번호`),
  -- 여러 열 FK는 한 열이라도 비어 있으면 검사하지 않는다. 실행만 채워 소유 검사를 피하는 것을 막는다
  CONSTRAINT `검사_지식_실행대화` CHECK (`실행_번호` IS NULL OR `대화_번호` IS NOT NULL),
  CONSTRAINT `검사_지식_근거실행` CHECK (`근거_기록_번호` IS NULL OR `실행_번호` IS NOT NULL),
  -- 근거 없는 지식은 '검증됨'이 될 수 없다
  CONSTRAINT `검사_지식_검증근거` CHECK (`검증_상태` <> 'verified' OR `출처_번호` IS NOT NULL OR `근거_기록_번호` IS NOT NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='같은 사용자의 다음 연구에 다시 쓰는 발견과 검색 경험';
