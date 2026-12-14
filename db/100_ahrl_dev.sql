-- [기능] 개발 과정을 증거로 남기는 3개 테이블. 대화 -> 메시지 -> 기록 순으로 연결된다
-- [원리] FOREIGN KEY 는 가리키는 행이 실제로 있어야 저장을 허용해 끊어진 연결을 막는다
-- [원리] UNIQUE 는 같은 값의 중복 저장을 거절하고, KEY(색인)는 찾기를 빠르게 하는 목차다
-- 개발팀 DB 스키마 (DB 이름 미지정: 실행 전에 대상 DB를 선택한다. 로컬 역사연구실_개발, 클라우드는 제공된 DB)
-- 모두 기록 테이블: 앱 계정은 SELECT·INSERT만 가진다. 정정은 새 행으로 남긴다.
-- 비밀값·수업 원문은 저장하지 않는다(저장 전 마스킹).

-- 개발_대화: 개발 AI의 대화 한 건
CREATE TABLE `개발_대화` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `오르카_세션번호` VARCHAR(64) NOT NULL COMMENT 'Orca 채팅 세션 식별값',
  `에이전트` ENUM('claude','codex','antigravity') NOT NULL COMMENT '어느 개발 AI의 대화인지',
  `제목` VARCHAR(200) NOT NULL COMMENT '사람이 알아보는 제목',
  `시작시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '시작한 시각(UTC)',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_개발대화_세션` (`오르카_세션번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='개발 AI의 대화 한 건';

-- 개발_메시지: 대화 안의 메시지 원문(수집: scripts/collect_dev.py, 원본 ID·원본 시각 보존 — 120 과 같은 정의)
CREATE TABLE `개발_메시지` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `대화_번호` BIGINT UNSIGNED NOT NULL COMMENT '이 행이 속한 대화의 번호',
  `순번` INT UNSIGNED NOT NULL COMMENT '같은 묶음 안에서의 차례(중복 불가)',
  `역할` ENUM('user','assistant','agent_mail','system') NOT NULL COMMENT '말한 쪽의 종류',
  `보낸이` VARCHAR(80) NOT NULL COMMENT '메시지를 보낸 쪽',
  `받는이` VARCHAR(80) NULL COMMENT '메시지를 받은 쪽',
  `내용` MEDIUMTEXT NOT NULL COMMENT '본문',
  `내용_해시` CHAR(64) NOT NULL COMMENT '본문이 바뀌지 않았는지 확인하는 지문',
  `원본_ID` VARCHAR(512) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL COMMENT '수집 원본의 고유 ID(출처 접두사 포함, 자르지 않음)',
  `발생시각` TIMESTAMP(6) NOT NULL COMMENT '원본 기준 시각(UTC). Orca 대화는 관측 시각(observedAt), 메일은 생성 시각',
  `생성시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT 'DB에 저장된 시각(UTC)',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_개발메시지_순번` (`대화_번호`, `순번`),
  UNIQUE KEY `유일_개발메시지_원본` (`원본_ID`),
  CONSTRAINT `참조_개발메시지_대화` FOREIGN KEY (`대화_번호`) REFERENCES `개발_대화` (`번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='대화 안의 메시지 원문. 원본_ID: 로컬은 수집 원본 ID, 클라우드는 HMAC 가명. 원본 발생시각 보존';

-- 개발_기록: 개발팀의 결정, 리뷰, 시험, 오류 기록
CREATE TABLE `개발_기록` (
  `번호` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '행마다 자동으로 붙는 고유 번호',
  `발생시각` TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) COMMENT '일이 일어난 시각(UTC)',
  `행위자` VARCHAR(40) NOT NULL COMMENT '누가 한 일인지',
  `기록_종류` ENUM('decision','review','test','error','install','commit') NOT NULL COMMENT '기록의 분류',
  `요약` VARCHAR(300) NOT NULL COMMENT '한 줄 요약',
  `상세` MEDIUMTEXT NULL COMMENT '자세한 설명',
  `참조` VARCHAR(200) NULL COMMENT '커밋 번호나 파일 경로 등 근거',
  `대화_번호` BIGINT UNSIGNED NULL COMMENT '이 행이 속한 대화의 번호',
  `원본_ID` VARCHAR(512) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL COMMENT '수집 원본의 고유 ID(수동 기록은 비움)',
  `기록시각` TIMESTAMP(6) NULL DEFAULT NULL COMMENT '일지에 처음 적은 시각(UTC). 확인 못 하면 비움',
  `기록시각_근거` VARCHAR(100) NULL DEFAULT NULL COMMENT '기록시각을 확인한 출처',
  PRIMARY KEY (`번호`),
  UNIQUE KEY `유일_개발기록_원본` (`원본_ID`),
  KEY `색인_개발기록_시각` (`발생시각`),
  KEY `색인_개발기록_종류` (`기록_종류`),
  CONSTRAINT `참조_개발기록_대화` FOREIGN KEY (`대화_번호`) REFERENCES `개발_대화` (`번호`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='개발팀의 결정, 리뷰, 시험, 오류 기록';
