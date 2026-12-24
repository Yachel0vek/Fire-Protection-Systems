USE kursovaya;
-- Рабочий сценарий курсовой. Выполнять в пустой учебной базе.
-- Основа: крутиков/Сделано/3/СПЗ — MySQL.sql.
-- Исходная периодичность 3 месяца используется как демонстрационное значение.
-- См. карту сверки перед утверждением схемы и испытаниями.

CREATE TABLE app_role (
    role_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO app_role VALUES
    (1, 'Администратор'),
    (2, 'Инспектор'),
    (3, 'Ответственное лицо'),
    (4, 'Инженер');

CREATE TABLE account_state (
    state_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO account_state VALUES
    (1, 'Активна'),
    (2, 'Заблокирована');

CREATE TABLE spz_type (
    type_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO spz_type VALUES
    (1, 'Пожарная сигнализация'),
    (2, 'Система оповещения'),
    (3, 'Установка пожаротушения');

CREATE TABLE spz_status (
    status_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO spz_status VALUES
    (1, 'Исправна'),
    (2, 'Неисправна'),
    (3, 'На обслуживании'),
    (4, 'Списана');

CREATE TABLE work_type (
    work_type_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO work_type VALUES
    (1, 'Плановое ТО'),
    (2, 'Проверка работоспособности'),
    (3, 'Ремонт');

CREATE TABLE maintenance_result (
    result_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO maintenance_result VALUES
    (1, 'Выполнено'),
    (2, 'Выявлена неисправность');

CREATE TABLE inspection_status (
    status_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO inspection_status VALUES
    (1, 'Назначена'),
    (2, 'Проведена'),
    (3, 'Отменена');

CREATE TABLE report_type (
    report_type_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(150) NOT NULL UNIQUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO report_type VALUES
    (1, 'Журнал учёта СПЗ'),
    (2, 'Журнал ТО за период'),
    (3, 'Перечень СПЗ с просроченным ТО');

CREATE TABLE term_parameter (
    name VARCHAR(80) PRIMARY KEY,
    value INTEGER NOT NULL,
    unit ENUM('day', 'month') NOT NULL,
    CHECK ((unit = 'day' AND value >= 0) OR (unit = 'month' AND value > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO term_parameter VALUES
    ('warning_days', 14, 'day'),
    ('default_maintenance_months', 3, 'month');

CREATE TABLE control_org (
    control_org_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(200) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE organization (
    organization_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    control_org_id INTEGER NOT NULL,
    name VARCHAR(200) NOT NULL,
    note VARCHAR(255),
    FOREIGN KEY (control_org_id) REFERENCES control_org (control_org_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE territory (
    territory_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    organization_id INTEGER NOT NULL,
    name VARCHAR(150) NOT NULL,
    note VARCHAR(255) NULL,
    FOREIGN KEY (organization_id) REFERENCES organization (organization_id),
    UNIQUE (organization_id, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE building (
    building_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    territory_id INTEGER NOT NULL,
    name VARCHAR(150) NOT NULL,
    note VARCHAR(255) NULL,
    FOREIGN KEY (territory_id) REFERENCES territory (territory_id),
    UNIQUE (territory_id, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE floor_level (
    floor_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    building_id INTEGER NOT NULL,
    floor_number INTEGER NOT NULL,
    note VARCHAR(255) NULL,
    FOREIGN KEY (building_id) REFERENCES building (building_id),
    UNIQUE (building_id, floor_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE room (
    room_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    floor_id INTEGER NOT NULL,
    room_number VARCHAR(50) NOT NULL,
    note VARCHAR(255) NULL,
    FOREIGN KEY (floor_id) REFERENCES floor_level (floor_id),
    UNIQUE (floor_id, room_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE user_account (
    user_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    login VARCHAR(80) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(150) NOT NULL,
    last_login_at DATETIME NULL,
    role_id INTEGER NOT NULL,
    state_id INTEGER NOT NULL,
    organization_id INTEGER,
    control_org_id INTEGER,
    responsible_organization_id INTEGER GENERATED ALWAYS AS (
        CASE WHEN role_id = 3 THEN organization_id ELSE NULL END
    ) STORED UNIQUE,
    FOREIGN KEY (role_id) REFERENCES app_role (role_id),
    FOREIGN KEY (state_id) REFERENCES account_state (state_id),
    FOREIGN KEY (organization_id) REFERENCES organization (organization_id),
    FOREIGN KEY (control_org_id) REFERENCES control_org (control_org_id),
    CHECK ((role_id = 1 AND organization_id IS NULL AND control_org_id IS NULL) OR (role_id = 2 AND organization_id IS NULL AND control_org_id IS NOT NULL) OR (role_id IN (3,4) AND organization_id IS NOT NULL AND control_org_id IS NULL))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE building_assignment (
    building_id INTEGER PRIMARY KEY,
    engineer_id INTEGER NOT NULL,
    FOREIGN KEY (building_id) REFERENCES building (building_id),
    FOREIGN KEY (engineer_id) REFERENCES user_account (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE equipment_model (
    model_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    manufacturer VARCHAR(150) NOT NULL,
    model_name VARCHAR(150) NOT NULL,
    UNIQUE (manufacturer, model_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE fire_system (
    spz_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    room_id INTEGER NOT NULL,
    type_id INTEGER NOT NULL,
    status_id INTEGER NOT NULL,
    inventory_number VARCHAR(50) NOT NULL UNIQUE,
    name VARCHAR(150) NOT NULL,
    model_id INTEGER,
    serial_number VARCHAR(80),
    commissioning_date DATE NOT NULL,
    maintenance_period_months INTEGER NOT NULL CHECK (maintenance_period_months > 0),
    initial_last_maintenance_date DATE,
    note VARCHAR(255),
    FOREIGN KEY (room_id) REFERENCES room (room_id),
    FOREIGN KEY (type_id) REFERENCES spz_type (type_id),
    FOREIGN KEY (status_id) REFERENCES spz_status (status_id),
    FOREIGN KEY (model_id) REFERENCES equipment_model (model_id),
    CHECK (initial_last_maintenance_date IS NULL OR initial_last_maintenance_date >= commissioning_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE maintenance_record (
    record_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    spz_id INTEGER NOT NULL,
    work_type_id INTEGER NOT NULL,
    result_id INTEGER NOT NULL,
    performed_date DATE NOT NULL,
    performer_name VARCHAR(150) NOT NULL,
    note VARCHAR(255),
    FOREIGN KEY (spz_id) REFERENCES fire_system (spz_id),
    FOREIGN KEY (work_type_id) REFERENCES work_type (work_type_id),
    FOREIGN KEY (result_id) REFERENCES maintenance_result (result_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX idx_record_spz_date ON maintenance_record (spz_id, performed_date);

CREATE TABLE inspection (
    inspection_id INTEGER PRIMARY KEY AUTO_INCREMENT,
    organization_id INTEGER NOT NULL,
    building_id INTEGER,
    inspector_id INTEGER NOT NULL,
    status_id INTEGER NOT NULL,
    planned_date DATE NOT NULL,
    result VARCHAR(500),
    note VARCHAR(255),
    FOREIGN KEY (organization_id) REFERENCES organization (organization_id),
    FOREIGN KEY (building_id) REFERENCES building (building_id),
    FOREIGN KEY (inspector_id) REFERENCES user_account (user_id),
    FOREIGN KEY (status_id) REFERENCES inspection_status (status_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE VIEW equipment_location AS SELECT s.spz_id, b.building_id, t.organization_id FROM fire_system s JOIN room r ON r.room_id=s.room_id JOIN floor_level f ON f.floor_id=r.floor_id JOIN building b ON b.building_id=f.building_id JOIN territory t ON t.territory_id=b.territory_id;

CREATE VIEW visible_equipment AS SELECT u.user_id, l.spz_id, l.organization_id FROM user_account u CROSS JOIN equipment_location l WHERE u.state_id=1 AND (u.role_id IN (1,2) OR (u.organization_id=l.organization_id AND (u.role_id=3 OR (u.role_id=4 AND EXISTS (SELECT 1 FROM building_assignment a WHERE a.building_id=l.building_id AND a.engineer_id=u.user_id)))));

CREATE VIEW maintenance_base AS SELECT s.spz_id, s.status_id, s.maintenance_period_months, CASE WHEN m.last_date > COALESCE(s.initial_last_maintenance_date,s.commissioning_date) THEN m.last_date ELSE COALESCE(s.initial_last_maintenance_date,s.commissioning_date) END AS base_date FROM fire_system s LEFT JOIN (SELECT spz_id, MAX(performed_date) AS last_date FROM maintenance_record
                JOIN work_type AS wt USING (work_type_id)
                JOIN maintenance_result AS mr USING (result_id)
                WHERE wt.name = 'Плановое ТО' AND mr.name = 'Выполнено'
                GROUP BY spz_id) m ON m.spz_id=s.spz_id;

CREATE VIEW maintenance_due AS SELECT spz_id, status_id, DATE_ADD(base_date, INTERVAL maintenance_period_months MONTH) AS due_date FROM maintenance_base;

CREATE VIEW maintenance_control AS SELECT d.*, DATEDIFF(due_date,CURRENT_DATE) AS days_left, CASE WHEN DATEDIFF(due_date,CURRENT_DATE) < 0 THEN 'Просрочено' WHEN DATEDIFF(due_date,CURRENT_DATE) <= p.value THEN 'Срок приближается' ELSE 'В норме' END AS term_status FROM maintenance_due d JOIN term_parameter p ON p.name='warning_days' AND p.unit='day';

INSERT INTO control_org VALUES
    (1, 'Учебный орган надзора');

INSERT INTO organization VALUES
    (1, 1, 'Колледж', NULL),
    (2, 1, 'Учебный центр', NULL);

INSERT INTO territory (territory_id, organization_id, name) VALUES
    (1, 1, 'Основная территория'),
    (2, 2, 'Основная территория');

INSERT INTO building (building_id, territory_id, name) VALUES
    (1, 1, 'Корпус 1'),
    (2, 1, 'Корпус 2'),
    (3, 2, 'Корпус 3'),
    (4, 2, 'Корпус 4');

INSERT INTO floor_level (floor_id, building_id, floor_number) VALUES
    (1, 1, 1),
    (2, 2, 1),
    (3, 3, 1),
    (4, 4, 1);

INSERT INTO room (room_id, floor_id, room_number) VALUES
    (1, 1, '101'),
    (2, 2, '101'),
    (3, 3, '101'),
    (4, 4, '101');

INSERT INTO user_account (user_id, login, password_hash, full_name, role_id, state_id, organization_id, control_org_id) VALUES
    (1, 'demo1', 'pbkdf2_sha256$600000$e028e5361afb4a1f2cfb85d4e88d7cf5$90e1be30b5cc122f935eebe4e3960598b48c8c8ee9a4848695977e7ccd4d5e64', 'Учебный пользователь 1', 1, 1, NULL, NULL),
    (2, 'demo2', 'pbkdf2_sha256$600000$03c03ffa86224e921a9b7627cd01b207$67aeb13336db588181b8ac33d1aa2d7ba530322ca771b1239448263506cd2e85', 'Учебный пользователь 2', 2, 1, NULL, 1),
    (3, 'demo3', 'pbkdf2_sha256$600000$28d84c3e7a0fc56448286014eaa4525d$c94b3b4703c69093bef31df66b7f9c87d6396d3d3f1a81e2e5824db3eed0847f', 'Учебный пользователь 3', 3, 1, 1, NULL),
    (4, 'demo4', 'pbkdf2_sha256$600000$1fabb94fd5d8a2852d5775973ee42a1f$f7b295dcc1eacc4a43fa6e7fc9ff661a5bad4753d43606869c98e75dce5d0d49', 'Учебный пользователь 4', 3, 1, 2, NULL),
    (5, 'demo5', 'pbkdf2_sha256$600000$7f2b90868ae1d7633babf3b89fdf3b48$58af0445ee51288ae6b556b79d86c05c14b0744824bd09cac6347f0ae98793d8', 'Учебный пользователь 5', 4, 1, 1, NULL),
    (6, 'demo6', 'pbkdf2_sha256$600000$4cfc900e9159d51df7c02eec45eb1620$122694d0e7bc3af6463da5f93a1a9bde5aae56196107cdf75a36dc146935b2bc', 'Учебный пользователь 6', 4, 1, 2, NULL);

INSERT INTO building_assignment VALUES
    (1, 5),
    (3, 6);

INSERT INTO equipment_model VALUES
    (1, 'Учебный производитель', 'АС-1'),
    (2, 'Учебный производитель', 'СО-2'),
    (3, 'Учебный производитель', 'АУ-3');

INSERT INTO fire_system VALUES
    (1, 1, 1, 1, 'СПЗ-001', 'Установка 1', 1, 'S-001', '2024-01-31', 3, NULL, NULL),
    (2, 2, 2, 1, 'СПЗ-002', 'Установка 2', 2, 'S-002', '2024-01-31', 3, NULL, NULL),
    (3, 3, 3, 1, 'СПЗ-003', 'Установка 3', 3, 'S-003', '2024-01-31', 3, NULL, NULL),
    (4, 4, 1, 1, 'СПЗ-004', 'Установка 4', 1, 'S-004', '2024-01-31', 3, NULL, NULL),
    (5, 1, 2, 1, 'СПЗ-005', 'Установка 5', 2, 'S-005', '2024-01-31', 3, NULL, NULL),
    (6, 2, 3, 1, 'СПЗ-006', 'Установка 6', 3, 'S-006', '2024-01-31', 3, NULL, NULL),
    (7, 3, 1, 1, 'СПЗ-007', 'Установка 7', 1, 'S-007', '2024-01-31', 3, NULL, NULL),
    (8, 4, 2, 1, 'СПЗ-008', 'Установка 8', 2, 'S-008', '2024-01-31', 3, NULL, NULL),
    (9, 1, 3, 1, 'СПЗ-009', 'Установка 9', 3, 'S-009', '2024-01-31', 3, NULL, NULL),
    (10, 2, 1, 1, 'СПЗ-010', 'Установка 10', 1, 'S-010', '2024-01-31', 3, NULL, NULL),
    (11, 3, 2, 1, 'СПЗ-011', 'Установка 11', 2, 'S-011', '2024-01-31', 3, NULL, NULL),
    (12, 4, 3, 1, 'СПЗ-012', 'Установка 12', 3, 'S-012', '2024-01-31', 3, NULL, NULL),
    (13, 1, 1, 1, 'СПЗ-013', 'Установка 13', 1, 'S-013', '2024-01-31', 3, NULL, NULL),
    (14, 2, 2, 1, 'СПЗ-014', 'Установка 14', 2, 'S-014', '2024-01-31', 3, NULL, NULL),
    (15, 3, 3, 1, 'СПЗ-015', 'Установка 15', 3, 'S-015', '2024-01-31', 3, NULL, NULL),
    (16, 4, 1, 1, 'СПЗ-016', 'Установка 16', 1, 'S-016', '2024-01-31', 3, NULL, NULL),
    (17, 1, 2, 1, 'СПЗ-017', 'Установка 17', 2, 'S-017', '2024-01-31', 3, NULL, NULL),
    (18, 2, 3, 1, 'СПЗ-018', 'Установка 18', 3, 'S-018', '2024-01-31', 3, NULL, NULL),
    (19, 3, 1, 1, 'СПЗ-019', 'Установка 19', 1, 'S-019', '2024-01-31', 3, NULL, NULL),
    (20, 4, 2, 1, 'СПЗ-020', 'Установка 20', 2, 'S-020', '2024-01-31', 3, NULL, NULL),
    (21, 1, 3, 1, 'СПЗ-021', 'Установка 21', 3, 'S-021', '2024-01-31', 3, NULL, NULL),
    (22, 2, 1, 1, 'СПЗ-022', 'Установка 22', 1, 'S-022', '2024-01-31', 3, NULL, NULL),
    (23, 3, 2, 1, 'СПЗ-023', 'Установка 23', 2, 'S-023', '2024-01-31', 3, NULL, NULL),
    (24, 4, 3, 1, 'СПЗ-024', 'Установка 24', 3, 'S-024', '2024-01-31', 3, NULL, NULL),
    (25, 1, 1, 1, 'СПЗ-025', 'Установка 25', 1, 'S-025', '2024-01-31', 3, NULL, NULL),
    (26, 2, 2, 1, 'СПЗ-026', 'Установка 26', 2, 'S-026', '2024-01-31', 3, NULL, NULL),
    (27, 3, 3, 1, 'СПЗ-027', 'Установка 27', 3, 'S-027', '2024-01-31', 3, NULL, NULL),
    (28, 4, 1, 1, 'СПЗ-028', 'Установка 28', 1, 'S-028', '2024-01-31', 3, NULL, NULL),
    (29, 1, 2, 1, 'СПЗ-029', 'Установка 29', 2, 'S-029', '2024-01-31', 3, NULL, NULL),
    (30, 2, 3, 4, 'СПЗ-030', 'Установка 30', 3, 'S-030', '2024-01-31', 3, NULL, NULL);

INSERT INTO maintenance_record VALUES
    (1, 1, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (2, 2, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (3, 3, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (4, 4, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (5, 5, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (6, 6, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (7, 7, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (8, 8, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (9, 9, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (10, 10, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (11, 11, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (12, 12, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (13, 13, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (14, 14, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (15, 15, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (16, 16, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (17, 17, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (18, 18, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (19, 19, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (20, 20, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (21, 21, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (22, 22, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (23, 23, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (24, 24, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (25, 25, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (26, 26, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (27, 27, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (28, 28, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (29, 29, 1, 1, '2026-01-15', 'Учебный исполнитель', NULL),
    (30, 1, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (31, 2, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (32, 3, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (33, 4, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (34, 5, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (35, 6, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (36, 7, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (37, 8, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (38, 9, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (39, 10, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (40, 11, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (41, 12, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (42, 13, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (43, 14, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (44, 15, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (45, 16, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (46, 17, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (47, 18, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (48, 19, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (49, 20, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (50, 21, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (51, 22, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (52, 23, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (53, 24, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (54, 25, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (55, 26, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (56, 27, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (57, 28, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (58, 29, 1, 1, '2026-03-15', 'Учебный исполнитель', NULL),
    (59, 1, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (60, 2, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (61, 3, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (62, 4, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (63, 5, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (64, 6, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (65, 7, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (66, 8, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (67, 9, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (68, 10, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (69, 11, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (70, 12, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (71, 13, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (72, 14, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (73, 15, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (74, 16, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (75, 17, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (76, 18, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (77, 19, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (78, 20, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (79, 21, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (80, 22, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (81, 23, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (82, 24, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (83, 25, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (84, 26, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (85, 27, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (86, 28, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (87, 29, 1, 1, '2026-05-15', 'Учебный исполнитель', NULL),
    (88, 1, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (89, 2, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (90, 3, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (91, 4, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (92, 5, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (93, 6, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (94, 7, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (95, 8, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (96, 9, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (97, 10, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (98, 11, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (99, 12, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL),
    (100, 13, 1, 1, '2026-07-15', 'Учебный исполнитель', NULL);

INSERT INTO inspection VALUES
    (1, 1, 1, 2, 1, '2026-12-01', NULL, NULL),
    (2, 2, NULL, 2, 2, '2026-10-15', 'Проверка завершена', NULL);
