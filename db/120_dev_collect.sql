-- [관리자용] 개발 기록 수집(scripts/collect_dev.py)을 위한 개발팀 표 보강. 로컬은 root, Layerbase 는 관리자 계정으로
-- 대상 DB(로컬 역사연구실_개발 / 클라우드 ai_historical_research_lab)를 선택한 뒤 실행한다.
-- [이유] 수집 정책(원본 ID·원본 시각 보존, 중복 방지·누락 복구)을 지키려면 메시지의 원본 ID·원본 시각과
--        기록의 원본 ID가 필요하다. 앱 계정은 SELECT·INSERT 만 쓰므로 UNIQUE 로 중복을 막는다(표 단위 권한이라 새 열에도 적용).
-- [사전 확인] 먼저 SELECT COUNT(*) FROM `개발_메시지`; 가 0 이어야 한다. 0이 아니면 실행하지 말고 보고한다
--        (기존 행의 원본 ID·시각을 임의로 만들지 않는다).
-- [사전 읽기] 아래 결과를 먼저 본다. 개발_메시지 행 수가 0 이고, 새 열·색인이 하나도 없거나(새로 적용) 모두 있을 때만(이미 적용) 진행한다.
--   SELECT COUNT(*) FROM `개발_메시지`;
--   SELECT table_name, column_name, collation_name, is_nullable FROM information_schema.columns
--    WHERE table_schema = DATABASE() AND column_name IN ('원본_ID', '발생시각') AND table_name IN ('개발_메시지', '개발_기록');
--   SELECT table_name, index_name FROM information_schema.statistics
--    WHERE table_schema = DATABASE() AND index_name IN ('유일_개발메시지_원본', '유일_개발기록_원본');
-- [적용 후] 같은 두 조회로 열 3개(메시지 원본_ID·발생시각, 기록 원본_ID)와 색인 2개를 확인한다.
--   일부만 있거나 정의(utf8mb4_bin, NULL 여부)가 다르면 다시 실행하지 말고 보고한다.
-- [재실행] IF NOT EXISTS 로 이미 있는 열·색인은 건너뛴다(최신 100 으로 만든 DB에 실행해도 바뀌지 않는다).
-- 원본_ID 는 바이트 단위로 비교(utf8mb4_bin)해 대소문자·유사 문자가 같은 값으로 취급되지 않게 한다.

ALTER TABLE `개발_메시지`
  ADD COLUMN IF NOT EXISTS `원본_ID` VARCHAR(512) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL
    COMMENT '수집 원본의 고유 ID(출처 접두사 포함, 자르지 않음)' AFTER `내용_해시`,
  ADD COLUMN IF NOT EXISTS `발생시각` TIMESTAMP(6) NOT NULL
    COMMENT '원본 기준 시각(UTC). Orca 대화는 관측 시각(observedAt), 메일은 생성 시각' AFTER `원본_ID`,
  ADD UNIQUE KEY IF NOT EXISTS `유일_개발메시지_원본` (`원본_ID`);

ALTER TABLE `개발_기록`
  ADD COLUMN IF NOT EXISTS `원본_ID` VARCHAR(512) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NULL
    COMMENT '수집 원본의 고유 ID(수동 기록은 비움)' AFTER `대화_번호`,
  ADD UNIQUE KEY IF NOT EXISTS `유일_개발기록_원본` (`원본_ID`);
