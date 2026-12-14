-- 개발_기록에 '기록시각' 열 2개를 더한다. 관리자 계정 전용. 로컬·클라우드에는 2026-12-14 에 적용했다.
-- 이미 만들어 둔 DB(예: 다른 PC)에만 필요하다. 새로 만드는 DB 는 100 에 같은 열이 들어 있다.
-- 기록시각 = 일지에 그 절을 처음 적은 것이 Orca 에서 확인된 시각(UTC). 일이 일어난 시각이 아니다. 확인 못 하면 NULL.
-- 적용은 tools/verification/record_fix.py --step column 으로 한다(대상 확인 뒤 실행). ALTER 는 자동 확정된다.
ALTER TABLE `개발_기록`
  ADD COLUMN IF NOT EXISTS `기록시각` TIMESTAMP(6) NULL DEFAULT NULL COMMENT '일지에 처음 적은 시각(UTC). 확인 못 하면 비움',
  ADD COLUMN IF NOT EXISTS `기록시각_근거` VARCHAR(100) NULL DEFAULT NULL COMMENT '기록시각을 확인한 출처';
