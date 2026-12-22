-- =============================================================
-- CampusGuard 建库建表脚本
-- MySQL 8.0 及以上，InnoDB，utf8mb4
-- 生成依据：docs/03-数据库设计.md 与开发文档第 11 章
-- 用法：mysql -u root -p < schema.sql
-- 本脚本可重复执行：CREATE IF NOT EXISTS + DROP TABLE IF EXISTS
-- =============================================================

CREATE DATABASE IF NOT EXISTS `campusguard`
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE `campusguard`;

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

DROP TABLE IF EXISTS `daily_statistics`;
DROP TABLE IF EXISTS `system_log`;
DROP TABLE IF EXISTS `disposal_feedback`;
DROP TABLE IF EXISTS `task_progress`;
DROP TABLE IF EXISTS `disposal_task`;
DROP TABLE IF EXISTS `event_review`;
DROP TABLE IF EXISTS `event_media`;
DROP TABLE IF EXISTS `event`;
DROP TABLE IF EXISTS `detection_task`;
DROP TABLE IF EXISTS `detection_rule`;
DROP TABLE IF EXISTS `algorithm_config`;
DROP TABLE IF EXISTS `model_version`;
DROP TABLE IF EXISTS `detection_region`;
DROP TABLE IF EXISTS `camera`;
DROP TABLE IF EXISTS `user_role`;
DROP TABLE IF EXISTS `user`;
DROP TABLE IF EXISTS `staff`;
DROP TABLE IF EXISTS `area`;
DROP TABLE IF EXISTS `role`;

SET FOREIGN_KEY_CHECKS = 1;

-- -------------------------------------------------------------
-- 1. 权限与组织域
-- -------------------------------------------------------------

CREATE TABLE `role` (
  `id`          SMALLINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `code`        VARCHAR(32)  NOT NULL COMMENT '角色代码 admin/guard/viewer',
  `name`        VARCHAR(32)  NOT NULL COMMENT '角色名称',
  `permissions` JSON         NOT NULL COMMENT '权限点数组',
  `description` VARCHAR(255) DEFAULT NULL,
  `created_at`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_role_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色';

CREATE TABLE `area` (
  `id`          INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `code`        VARCHAR(32)  NOT NULL COMMENT '区域代码 AREA-LAB',
  `name`        VARCHAR(64)  NOT NULL COMMENT '区域名称',
  `description` VARCHAR(255) DEFAULT NULL,
  `enabled`     TINYINT      NOT NULL DEFAULT 1,
  `created_at`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_area_code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='责任区域（保安亭）';

CREATE TABLE `staff` (
  `id`         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `name`       VARCHAR(32)  NOT NULL COMMENT '姓名',
  `area_id`    INT UNSIGNED DEFAULT NULL COMMENT '常驻责任区域',
  `phone`      VARCHAR(20)  DEFAULT NULL,
  `enabled`    TINYINT      NOT NULL DEFAULT 1 COMMENT '离职后置 0，不再出现在选人列表',
  `created_at` DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_staff_area` (`area_id`),
  KEY `idx_staff_name` (`name`),
  CONSTRAINT `fk_staff_area` FOREIGN KEY (`area_id`) REFERENCES `area` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='自然人安保人员（不对应登录）';

CREATE TABLE `user` (
  `id`              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `username`        VARCHAR(32)     NOT NULL COMMENT '登录名',
  `password_hash`   VARCHAR(100)    NOT NULL COMMENT 'bcrypt 哈希',
  `real_name`       VARCHAR(32)     NOT NULL COMMENT '个人账号填姓名，岗位账号填岗位名',
  `account_type`    VARCHAR(16)     NOT NULL DEFAULT 'personal' COMMENT 'personal 个人账号 / post 岗位账号',
  `area_id`         INT UNSIGNED    DEFAULT NULL COMMENT '岗位账号所属区域，个人账号为空',
  `staff_id`        BIGINT UNSIGNED DEFAULT NULL COMMENT '个人账号绑定的自然人；岗位账号为空，操作时自选',
  `dept`            VARCHAR(64)     DEFAULT NULL COMMENT '所属部门',
  `phone`           VARCHAR(20)     DEFAULT NULL,
  `status`          TINYINT         NOT NULL DEFAULT 1 COMMENT '1启用 0停用',
  `must_change_pwd` TINYINT         NOT NULL DEFAULT 0 COMMENT '1下次登录强制改密',
  `fail_count`      TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '连续登录失败次数',
  `locked_until`    DATETIME        DEFAULT NULL COMMENT '锁定截止时间',
  `last_login_at`   DATETIME        DEFAULT NULL,
  `last_login_ip`   VARCHAR(45)     DEFAULT NULL,
  `created_at`      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at`      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `deleted_at`      DATETIME        DEFAULT NULL COMMENT '逻辑删除',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_user_username` (`username`),
  KEY `idx_user_status` (`status`),
  KEY `idx_user_area` (`area_id`),
  KEY `idx_user_staff` (`staff_id`),
  CONSTRAINT `fk_user_area`  FOREIGN KEY (`area_id`)  REFERENCES `area` (`id`)  ON DELETE SET NULL,
  CONSTRAINT `fk_user_staff` FOREIGN KEY (`staff_id`) REFERENCES `staff` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='登录账号（个人或岗位）';

CREATE TABLE `user_role` (
  `user_id` BIGINT UNSIGNED   NOT NULL,
  `role_id` SMALLINT UNSIGNED NOT NULL,
  PRIMARY KEY (`user_id`, `role_id`),
  KEY `idx_ur_role` (`role_id`),
  CONSTRAINT `fk_ur_user` FOREIGN KEY (`user_id`) REFERENCES `user` (`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_ur_role` FOREIGN KEY (`role_id`) REFERENCES `role` (`id`) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='用户角色关联';

-- -------------------------------------------------------------
-- 2. 设备与配置域
-- -------------------------------------------------------------

CREATE TABLE `camera` (
  `id`            INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `code`          VARCHAR(32)  NOT NULL COMMENT '摄像头编号 CAM-01',
  `name`          VARCHAR(64)  NOT NULL COMMENT '安装位置名称',
  `area_id`       INT UNSIGNED DEFAULT NULL COMMENT '所属责任区域',
  `scene`         VARCHAR(32)  DEFAULT NULL COMMENT '场景类型',
  `source_type`   TINYINT      NOT NULL DEFAULT 1 COMMENT '1本地视频 2RTSP',
  `source_path`   VARCHAR(255) DEFAULT NULL COMMENT '原始素材或流地址，出证据用',
  `detect_path`   VARCHAR(255) DEFAULT NULL COMMENT '检测版素材 480p/5fps，推理用',
  `fps_original`  SMALLINT     NOT NULL DEFAULT 25 COMMENT '原始帧率',
  `status`        TINYINT      NOT NULL DEFAULT 0 COMMENT '1在线 0离线',
  `last_heartbeat` DATETIME    DEFAULT NULL,
  `thumb_path`    VARCHAR(255) DEFAULT NULL,
  `enabled`       TINYINT      NOT NULL DEFAULT 1,
  `created_at`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_camera_code` (`code`),
  KEY `idx_camera_area` (`area_id`),
  CONSTRAINT `fk_camera_area` FOREIGN KEY (`area_id`) REFERENCES `area` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='摄像头';

CREATE TABLE `detection_region` (
  `id`          INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `camera_id`   INT UNSIGNED NOT NULL,
  `name`        VARCHAR(64)  NOT NULL,
  `region_type` VARCHAR(32)  NOT NULL COMMENT 'forbidden/parking/fire_lane/monitor',
  `points`      JSON         NOT NULL COMMENT '归一化多边形顶点 [[x,y],...] 取值 0~1',
  `buffer_px`   SMALLINT     NOT NULL DEFAULT 8 COMMENT '边缘缓冲带宽度，按 480p 计',
  `enabled`     TINYINT      NOT NULL DEFAULT 1,
  `created_at`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_region_camera` (`camera_id`),
  CONSTRAINT `fk_region_camera` FOREIGN KEY (`camera_id`) REFERENCES `camera` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='检测区域';

CREATE TABLE `model_version` (
  `id`            INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `name`          VARCHAR(64)  NOT NULL,
  `model_type`    VARCHAR(16)  NOT NULL COMMENT 'general/special',
  `version`       VARCHAR(32)  NOT NULL,
  `weights_path`  VARCHAR(255) NOT NULL,
  `classes`       JSON         NOT NULL COMMENT '类别名数组，下标即 class id',
  `imgsz`         SMALLINT     NOT NULL DEFAULT 640,
  `map50`         DECIMAL(5,4) DEFAULT NULL,
  `map50_95`      DECIMAL(5,4) DEFAULT NULL,
  `is_active`     TINYINT      NOT NULL DEFAULT 0,
  `trained_at`    DATETIME     DEFAULT NULL,
  `created_at`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_mv_type_active` (`model_type`, `is_active`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='模型版本';

CREATE TABLE `algorithm_config` (
  `id`                INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `camera_id`         INT UNSIGNED NOT NULL,
  `general_model_id`  INT UNSIGNED DEFAULT NULL,
  `special_model_id`  INT UNSIGNED DEFAULT NULL,
  `infer_fps`         TINYINT      NOT NULL DEFAULT 5,
  `batch_size`        TINYINT      NOT NULL DEFAULT 4,
  `imgsz`             SMALLINT     NOT NULL DEFAULT 480,
  `enabled`           TINYINT      NOT NULL DEFAULT 1,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_ac_camera` (`camera_id`),
  KEY `idx_ac_general` (`general_model_id`),
  KEY `idx_ac_special` (`special_model_id`),
  CONSTRAINT `fk_ac_camera`  FOREIGN KEY (`camera_id`)        REFERENCES `camera` (`id`)        ON DELETE CASCADE,
  CONSTRAINT `fk_ac_general` FOREIGN KEY (`general_model_id`) REFERENCES `model_version` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_ac_special` FOREIGN KEY (`special_model_id`) REFERENCES `model_version` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='算法运行配置（怎么算）';

CREATE TABLE `detection_rule` (
  `id`                     INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `camera_id`              INT UNSIGNED NOT NULL,
  `region_id`              INT UNSIGNED DEFAULT NULL,
  `event_type`             VARCHAR(32)  NOT NULL COMMENT 'fire/smoke/fall/intrusion/illegal_park/fire_lane',
  `model_type`             VARCHAR(16)  NOT NULL COMMENT 'general/special',
  `class_names`            JSON         NOT NULL COMMENT '命中哪些类别才算数',
  `conf_threshold`         DECIMAL(4,3) NOT NULL DEFAULT 0.400,
  `confirm_frames`         SMALLINT     NOT NULL DEFAULT 0 COMMENT '连续确认帧数，跟踪类填 0',
  `min_duration_sec`       SMALLINT     NOT NULL DEFAULT 3,
  `max_gap_frames`         SMALLINT     NOT NULL DEFAULT 3 COMMENT '风险短暂消失容忍帧数',
  `stationary_threshold_px` SMALLINT    NOT NULL DEFAULT 0 COMMENT '静止判定位移阈值，按 480p 计',
  `cooldown_sec`           INT          NOT NULL DEFAULT 120,
  `active_start`           TIME         DEFAULT NULL COMMENT '生效时段起，空为全天',
  `active_end`             TIME         DEFAULT NULL,
  `level_rules`            JSON         DEFAULT NULL COMMENT '分级依据',
  `enabled`                TINYINT      NOT NULL DEFAULT 1,
  `created_at`             DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at`             DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_rule_camera_type` (`camera_id`, `event_type`),
  KEY `idx_rule_region` (`region_id`),
  CONSTRAINT `fk_rule_camera` FOREIGN KEY (`camera_id`) REFERENCES `camera` (`id`)           ON DELETE CASCADE,
  CONSTRAINT `fk_rule_region` FOREIGN KEY (`region_id`) REFERENCES `detection_region` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='检测规则（算出来怎么判）';

CREATE TABLE `detection_task` (
  `id`            INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `camera_id`     INT UNSIGNED NOT NULL COMMENT '绑定的摄像头，按该路规则推理',
  `source_path`   VARCHAR(255) NOT NULL COMMENT '上传原片相对 static/ 路径，出证据与转码用',
  `status`        VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT 'pending/queued/running/done/failed',
  `event_count`   INT          NOT NULL DEFAULT 0 COMMENT '本任务检出的事件数，含 0',
  `error_message` VARCHAR(500) DEFAULT NULL COMMENT '失败原因，成功为 NULL',
  `created_at`    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `started_at`    DATETIME     DEFAULT NULL COMMENT '算法领取时间',
  `finished_at`   DATETIME     DEFAULT NULL COMMENT '算法完成回执时间',
  PRIMARY KEY (`id`),
  KEY `idx_task_camera_status` (`camera_id`, `status`),
  KEY `idx_task_status` (`status`, `id`),
  CONSTRAINT `fk_task_camera` FOREIGN KEY (`camera_id`) REFERENCES `camera` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='检测任务（前端上传视频、算法领取执行）';

-- -------------------------------------------------------------
-- 3. 事件域
-- -------------------------------------------------------------

CREATE TABLE `event` (
  `id`               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `event_no`         VARCHAR(32)  NOT NULL COMMENT 'AL-yyyymmdd-nnnn',
  `event_key`        VARCHAR(160) DEFAULT NULL COMMENT '算法去重键，同一 key 仅在事件未结束期间唯一',
  `camera_id`        INT UNSIGNED NOT NULL,
  `region_id`        INT UNSIGNED DEFAULT NULL,
  `rule_id`          INT UNSIGNED DEFAULT NULL,
  `model_version_id` INT UNSIGNED DEFAULT NULL,
  `target_id`        VARCHAR(32)  DEFAULT NULL COMMENT '跟踪编号，火烟可空',
  `event_type`       VARCHAR(32)  NOT NULL,
  `event_level`      VARCHAR(8)   NOT NULL DEFAULT 'mid' COMMENT 'high/mid/low',
  `start_time`       DATETIME(3)  NOT NULL,
  `end_time`         DATETIME(3)  DEFAULT NULL COMMENT '空表示仍在持续',
  `duration_sec`     INT          NOT NULL DEFAULT 0,
  `confidence`       DECIMAL(4,3) DEFAULT NULL,
  `status`           VARCHAR(16)  NOT NULL DEFAULT 'pending' COMMENT '见 05 状态机',
  `snapshot_path`    VARCHAR(255) DEFAULT NULL COMMENT '首图冗余，列表页直出',
  `created_at`       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at`       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_event_no` (`event_no`),
  KEY `idx_event_status` (`status`),
  KEY `idx_event_camera_time` (`camera_id`, `start_time`),
  KEY `idx_event_time` (`start_time`),
  KEY `idx_event_type` (`event_type`),
  KEY `idx_event_rule` (`rule_id`),
  KEY `idx_event_key` (`event_key`),
  CONSTRAINT `fk_event_camera`  FOREIGN KEY (`camera_id`)        REFERENCES `camera` (`id`)        ON DELETE RESTRICT,
  CONSTRAINT `fk_event_region`  FOREIGN KEY (`region_id`)        REFERENCES `detection_region` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_event_rule`    FOREIGN KEY (`rule_id`)          REFERENCES `detection_rule` (`id`) ON DELETE SET NULL,
  CONSTRAINT `fk_event_model`   FOREIGN KEY (`model_version_id`) REFERENCES `model_version` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='疑似事件';

CREATE TABLE `event_media` (
  `id`         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `event_id`   BIGINT UNSIGNED NOT NULL,
  `media_type` VARCHAR(16)  NOT NULL COMMENT 'snapshot/clip/thumb',
  `path`       VARCHAR(255) NOT NULL COMMENT '相对 static/ 的路径',
  `offset_sec` SMALLINT     NOT NULL DEFAULT 0 COMMENT '相对 start_time 的秒偏移',
  `file_size`  INT UNSIGNED DEFAULT NULL,
  `created_at` DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_media_event` (`event_id`, `media_type`),
  CONSTRAINT `fk_media_event` FOREIGN KEY (`event_id`) REFERENCES `event` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='事件媒体';

CREATE TABLE `event_review` (
  `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `event_id`    BIGINT UNSIGNED NOT NULL,
  `reviewer_id` BIGINT UNSIGNED NOT NULL COMMENT '登录账号，岗位账号时为工位',
  `staff_id`    BIGINT UNSIGNED DEFAULT NULL COMMENT '实际操作人；个人账号可空',
  `review_type` VARCHAR(16)  NOT NULL COMMENT 'initial/recheck',
  `result`      VARCHAR(16)  NOT NULL COMMENT 'valid/invalid/pass/return',
  `note`        VARCHAR(500) DEFAULT NULL,
  `reviewed_at` DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_review_event` (`event_id`),
  KEY `idx_review_reviewer` (`reviewer_id`),
  KEY `idx_review_staff` (`staff_id`),
  CONSTRAINT `fk_review_event`    FOREIGN KEY (`event_id`)    REFERENCES `event` (`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_review_reviewer` FOREIGN KEY (`reviewer_id`) REFERENCES `user` (`id`)  ON DELETE RESTRICT,
  CONSTRAINT `fk_review_staff`    FOREIGN KEY (`staff_id`)    REFERENCES `staff` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='复核与复查';

-- -------------------------------------------------------------
-- 4. 处置域
-- -------------------------------------------------------------

CREATE TABLE `disposal_task` (
  `id`           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `task_no`      VARCHAR(32)  NOT NULL COMMENT 'TK-yyyymmdd-nnnn',
  `event_id`     BIGINT UNSIGNED NOT NULL,
  `assigner_id`  BIGINT UNSIGNED NOT NULL,
  `assignee_id`  BIGINT UNSIGNED NOT NULL COMMENT '承接账号，通常是区域岗位账号',
  `handler_staff_id` BIGINT UNSIGNED DEFAULT NULL COMMENT '实际接单人，接单时确定',
  `title`        VARCHAR(128) NOT NULL,
  `content`      TEXT         DEFAULT NULL,
  `priority`     VARCHAR(8)   NOT NULL DEFAULT 'mid',
  `deadline`     DATETIME     DEFAULT NULL,
  `status`       VARCHAR(16)  NOT NULL DEFAULT 'pending_accept' COMMENT '见 05 状态机',
  `accepted_at`  DATETIME     DEFAULT NULL,
  `started_at`   DATETIME     DEFAULT NULL,
  `submitted_at` DATETIME     DEFAULT NULL,
  `finished_at`  DATETIME     DEFAULT NULL,
  `created_at`   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at`   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_task_no` (`task_no`),
  KEY `idx_task_event` (`event_id`),
  KEY `idx_task_assignee_status` (`assignee_id`, `status`),
  KEY `idx_task_deadline` (`deadline`),
  KEY `idx_task_handler` (`handler_staff_id`),
  CONSTRAINT `fk_task_event`    FOREIGN KEY (`event_id`)    REFERENCES `event` (`id`) ON DELETE RESTRICT,
  CONSTRAINT `fk_task_assigner` FOREIGN KEY (`assigner_id`) REFERENCES `user` (`id`)  ON DELETE RESTRICT,
  CONSTRAINT `fk_task_assignee` FOREIGN KEY (`assignee_id`) REFERENCES `user` (`id`)  ON DELETE RESTRICT,
  CONSTRAINT `fk_task_handler`  FOREIGN KEY (`handler_staff_id`) REFERENCES `staff` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='处置任务';

CREATE TABLE `task_progress` (
  `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `task_id`     BIGINT UNSIGNED NOT NULL,
  `operator_id` BIGINT UNSIGNED NOT NULL COMMENT '登录账号',
  `staff_id`    BIGINT UNSIGNED DEFAULT NULL COMMENT '实际操作人；岗位账号必填',
  `action`      VARCHAR(16)  NOT NULL COMMENT 'create/accept/start/note/submit/return/complete/cancel',
  `from_status` VARCHAR(16)  DEFAULT NULL,
  `to_status`   VARCHAR(16)  DEFAULT NULL,
  `content`     VARCHAR(500) DEFAULT NULL,
  `created_at`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_progress_task` (`task_id`),
  KEY `idx_progress_staff` (`staff_id`),
  CONSTRAINT `fk_progress_task`     FOREIGN KEY (`task_id`)     REFERENCES `disposal_task` (`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_progress_operator` FOREIGN KEY (`operator_id`) REFERENCES `user` (`id`) ON DELETE RESTRICT,
  CONSTRAINT `fk_progress_staff`    FOREIGN KEY (`staff_id`)    REFERENCES `staff` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='任务进度流水';

CREATE TABLE `disposal_feedback` (
  `id`           BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `task_id`      BIGINT UNSIGNED NOT NULL,
  `submitter_id` BIGINT UNSIGNED NOT NULL COMMENT '登录账号',
  `staff_id`     BIGINT UNSIGNED DEFAULT NULL COMMENT '实际操作人；岗位账号必填',
  `content`      TEXT         NOT NULL COMMENT '现场情况说明',
  `result`       VARCHAR(64)  DEFAULT NULL COMMENT '现场处置/通知上级/记录备案等',
  `media_paths`  JSON         DEFAULT NULL COMMENT '附件路径数组',
  `created_at`   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_feedback_task` (`task_id`),
  KEY `idx_feedback_staff` (`staff_id`),
  CONSTRAINT `fk_feedback_task`      FOREIGN KEY (`task_id`)      REFERENCES `disposal_task` (`id`) ON DELETE CASCADE,
  CONSTRAINT `fk_feedback_submitter` FOREIGN KEY (`submitter_id`) REFERENCES `user` (`id`) ON DELETE RESTRICT,
  CONSTRAINT `fk_feedback_staff`     FOREIGN KEY (`staff_id`)     REFERENCES `staff` (`id`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='处置反馈';

-- -------------------------------------------------------------
-- 5. 支撑域
-- -------------------------------------------------------------

CREATE TABLE `system_log` (
  `id`          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `user_id`     BIGINT UNSIGNED DEFAULT NULL,
  `module`      VARCHAR(32)  NOT NULL COMMENT 'auth/account/event/task/camera/system',
  `action`      VARCHAR(64)  NOT NULL COMMENT '动作代码，如 event.review',
  `target_type` VARCHAR(32)  DEFAULT NULL,
  `target_id`   VARCHAR(64)  DEFAULT NULL,
  `detail`      JSON         DEFAULT NULL,
  `ip`          VARCHAR(45)  DEFAULT NULL,
  `success`     TINYINT      NOT NULL DEFAULT 1,
  `created_at`  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_log_user_time` (`user_id`, `created_at`),
  KEY `idx_log_module` (`module`),
  KEY `idx_log_time` (`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='系统操作日志';

CREATE TABLE `daily_statistics` (
  `id`                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  `stat_date`           DATE         NOT NULL,
  `dim_type`            VARCHAR(16)  NOT NULL COMMENT 'total/event_type/area',
  `dim_value`           VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '维度取值，total 行填空串',
  `total_events`        INT          NOT NULL DEFAULT 0,
  `valid_events`        INT          NOT NULL DEFAULT 0,
  `false_alarm`         INT          NOT NULL DEFAULT 0,
  `archived`            INT          NOT NULL DEFAULT 0,
  `avg_dispose_minutes` INT          DEFAULT NULL,
  `closure_rate`        DECIMAL(5,2) DEFAULT NULL COMMENT '闭环率 %',
  `created_at`          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at`          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_stat` (`stat_date`, `dim_type`, `dim_value`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='每日统计';

-- =============================================================
-- 初始数据
-- 用户表不放种子数据：password_hash 必须由 bcrypt 现算，
-- 直接写死会在换机器后无法登录。用 server/scripts/init_data.py 创建。
-- 该脚本要建两类账号：
--   个人账号   admin / admin01（account_type=personal，staff_id 绑定本人）
--   岗位账号   post-teach / post-lab / post-dorm / post-lib / post-fire / post-gate
--              （account_type=post，area_id 分别指向 1~6，密码各区域共用）
-- =============================================================

INSERT INTO `role` (`code`, `name`, `permissions`, `description`) VALUES
('admin',  '系统管理员', JSON_ARRAY(
    'account:view','account:manage','camera:view','camera:manage',
    'rule:view','rule:manage','event:view','event:review',
    'task:view','task:dispatch','task:handle','task:recheck',
    'stat:view','stat:export','log:view'), '全部权限'),
('guard',  '安保人员', JSON_ARRAY(
    'camera:view','event:view','event:review',
    'task:view','task:handle','stat:view'), '告警复核与现场处置'),
('viewer', '普通查看', JSON_ARRAY(
    'event:view','stat:view'), '只读，用于领导查看');

INSERT INTO `area` (`id`, `code`, `name`, `description`) VALUES
(1, 'AREA-TEACH', '教学楼',    '第三教学楼及连廊，覆盖走廊、楼梯间'),
(2, 'AREA-LAB',   '实验楼',    '实验楼 B 座，含化学实验室与仪器间'),
(3, 'AREA-DORM',  '宿舍区',    '学生宿舍 7 号楼及周边楼道'),
(4, 'AREA-LIB',   '图书馆',    '图书馆及自习区域'),
(5, 'AREA-FIRE',  '消防通道',  '地下车库消防通道与应急疏散通道'),
(6, 'AREA-GATE',  '校门',      '校门东侧单行通道与出入口');

INSERT INTO `staff` (`id`, `name`, `area_id`, `phone`, `enabled`) VALUES
(1, '王强', 1, '139****5582', 1),
(2, '陈明', 2, '137****9014', 1),
(3, '刘洋', 3, '135****7743', 1),
(4, '赵敏', 4, '136****3320', 1),
(5, '孙浩', 5, '150****1187', 1),
(6, '周涛', 6, '138****6690', 1),
(7, '吴磊', 1, '133****4415', 1),
(8, '郑凯', 5, '131****7728', 1);

INSERT INTO `camera` (`code`, `name`, `area_id`, `scene`, `source_type`, `source_path`, `detect_path`, `fps_original`, `enabled`) VALUES
('CAM-01', '第三教学楼 3F 走廊东',    1, 'corridor',   1, 'media/cam01.mp4', 'media/cam01_detect.mp4', 25, 1),
('CAM-02', '实验楼 B204 化学实验室',  2, 'lab',        1, 'media/cam02.mp4', 'media/cam02_detect.mp4', 25, 1),
('CAM-03', '学生宿舍 7 号楼 2F 楼道', 3, 'corridor',   1, 'media/cam03.mp4', 'media/cam03_detect.mp4', 25, 1),
('CAM-04', '图书馆 1F 大厅',          4, 'library',    1, 'media/cam04.mp4', 'media/cam04_detect.mp4', 25, 1),
('CAM-05', '地下车库 消防通道 A 段',  5, 'garage',     1, 'media/cam05.mp4', 'media/cam05_detect.mp4', 25, 1),
('CAM-06', '校门东侧 单行通道',       6, 'gate',       1, 'media/cam06.mp4', 'media/cam06_detect.mp4', 25, 1);

INSERT INTO `model_version` (`name`, `model_type`, `version`, `weights_path`, `classes`, `imgsz`, `is_active`, `trained_at`) VALUES
('YOLOv8s 通用目标检测', 'general', 'coco-v1', 'yolov8/yolov8s.pt',
 JSON_ARRAY('person','bicycle','car','motorcycle','bus','truck'), 640, 1, NULL),
('校园安全专项检测', 'special', 'v1.0', 'yolov8/runs/campus_safety_5cls/weights/best.pt',
 JSON_ARRAY('cloud','fall','fire','flame','smoke'), 640, 1, '2026-12-13 17:22:00');

INSERT INTO `algorithm_config` (`camera_id`, `general_model_id`, `special_model_id`, `infer_fps`, `batch_size`, `imgsz`, `enabled`)
SELECT c.`id`, g.`id`, s.`id`, 5, 4, 480, 1
FROM `camera` c
JOIN `model_version` g ON g.`model_type` = 'general'
JOIN `model_version` s ON s.`model_type` = 'special'
WHERE c.`code` IN ('CAM-01','CAM-02','CAM-03','CAM-04','CAM-05','CAM-06');

INSERT INTO `detection_region` (`camera_id`, `name`, `region_type`, `points`, `buffer_px`)
SELECT `id`, '实验室核心操作区', 'forbidden', JSON_ARRAY(
  JSON_ARRAY(0.38,0.30), JSON_ARRAY(0.72,0.28),
  JSON_ARRAY(0.78,0.76), JSON_ARRAY(0.34,0.78)), 8
FROM `camera` WHERE `code` = 'CAM-02';

INSERT INTO `detection_region` (`camera_id`, `name`, `region_type`, `points`, `buffer_px`)
SELECT `id`, '消防通道 A 段禁停区', 'fire_lane', JSON_ARRAY(
  JSON_ARRAY(0.10,0.55), JSON_ARRAY(0.92,0.52),
  JSON_ARRAY(0.94,0.88), JSON_ARRAY(0.08,0.90)), 10
FROM `camera` WHERE `code` = 'CAM-05';

INSERT INTO `detection_region` (`camera_id`, `name`, `region_type`, `points`, `buffer_px`)
SELECT `id`, '校门东侧禁停区', 'parking', JSON_ARRAY(
  JSON_ARRAY(0.18,0.48), JSON_ARRAY(0.86,0.46),
  JSON_ARRAY(0.90,0.82), JSON_ARRAY(0.14,0.84)), 10
FROM `camera` WHERE `code` = 'CAM-06';

-- 规则：火烟跌倒按连续帧确认，入侵违停通道占用按跟踪时长确认
INSERT INTO `detection_rule`
  (`camera_id`, `region_id`, `event_type`, `model_type`, `class_names`, `conf_threshold`,
   `confirm_frames`, `min_duration_sec`, `max_gap_frames`, `stationary_threshold_px`, `cooldown_sec`, `level_rules`)
SELECT c.`id`, NULL, 'fire', 'special', JSON_ARRAY('fire','flame'), 0.350, 3, 2, 3, 0, 60,
       JSON_OBJECT('default','high')
FROM `camera` c WHERE c.`code` IN ('CAM-01','CAM-02','CAM-03');

INSERT INTO `detection_rule`
  (`camera_id`, `region_id`, `event_type`, `model_type`, `class_names`, `conf_threshold`,
   `confirm_frames`, `min_duration_sec`, `max_gap_frames`, `stationary_threshold_px`, `cooldown_sec`, `level_rules`)
SELECT c.`id`, NULL, 'smoke', 'special', JSON_ARRAY('smoke'), 0.400, 5, 3, 4, 0, 90,
       JSON_OBJECT('default','high')
FROM `camera` c WHERE c.`code` IN ('CAM-01','CAM-02','CAM-03','CAM-04');

INSERT INTO `detection_rule`
  (`camera_id`, `region_id`, `event_type`, `model_type`, `class_names`, `conf_threshold`,
   `confirm_frames`, `min_duration_sec`, `max_gap_frames`, `stationary_threshold_px`, `cooldown_sec`, `level_rules`)
SELECT c.`id`, NULL, 'fall', 'special', JSON_ARRAY('fall'), 0.450, 4, 2, 3, 0, 60,
       JSON_OBJECT('default','mid')
FROM `camera` c WHERE c.`code` IN ('CAM-01','CAM-03','CAM-04');

INSERT INTO `detection_rule`
  (`camera_id`, `region_id`, `event_type`, `model_type`, `class_names`, `conf_threshold`,
   `confirm_frames`, `min_duration_sec`, `max_gap_frames`, `stationary_threshold_px`, `cooldown_sec`, `level_rules`)
SELECT c.`id`, r.`id`, 'intrusion', 'general', JSON_ARRAY('person'), 0.450, 0, 3, 5, 0, 120,
       JSON_OBJECT('default','high')
FROM `camera` c JOIN `detection_region` r ON r.`camera_id` = c.`id`
WHERE c.`code` = 'CAM-02';

INSERT INTO `detection_rule`
  (`camera_id`, `region_id`, `event_type`, `model_type`, `class_names`, `conf_threshold`,
   `confirm_frames`, `min_duration_sec`, `max_gap_frames`, `stationary_threshold_px`, `cooldown_sec`, `level_rules`)
SELECT c.`id`, r.`id`, 'illegal_park', 'general', JSON_ARRAY('car','truck','bus'), 0.500, 0, 180, 15, 15, 300,
       JSON_OBJECT('default','mid')
FROM `camera` c JOIN `detection_region` r ON r.`camera_id` = c.`id`
WHERE c.`code` = 'CAM-06';

INSERT INTO `detection_rule`
  (`camera_id`, `region_id`, `event_type`, `model_type`, `class_names`, `conf_threshold`,
   `confirm_frames`, `min_duration_sec`, `max_gap_frames`, `stationary_threshold_px`, `cooldown_sec`, `level_rules`)
SELECT c.`id`, r.`id`, 'fire_lane', 'general', JSON_ARRAY('car','truck','bus'), 0.500, 0, 120, 15, 10, 300,
       JSON_OBJECT('default','high')
FROM `camera` c JOIN `detection_region` r ON r.`camera_id` = c.`id`
WHERE c.`code` = 'CAM-05';

-- 执行完成后用 server/scripts/init_data.py 创建初始账号（个人 + 岗位），或手工插入：
-- INSERT INTO `user` (username, password_hash, real_name, account_type, area_id, staff_id, dept, status)
-- VALUES ('admin', '<bcrypt hash>', '张伟', 'personal', NULL, NULL, '保卫处 · 信息科', 1),
--        ('post-lab', '<bcrypt hash>', '实验楼保安亭', 'post', 2, NULL, '保卫处 · 安保一队', 1);
