-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS infra;

CREATE TABLE infra.incident (
	institution_id BINARY(16) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	summary VARCHAR(500) NOT NULL, 
	opened_at DATETIME(6) NOT NULL, 
	resolved_at DATETIME(6), 
	resolution VARCHAR(500), 
	resolved_by BINARY(16), 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	created_by BINARY(16), 
	updated_by BINARY(16), 
	row_version INTEGER NOT NULL, 
	source_system VARCHAR(64), 
	source_ref VARCHAR(128), 
	id BINARY(16) NOT NULL, 
	CONSTRAINT pk_incident PRIMARY KEY (id), 
	CONSTRAINT ck_incident_kind CHECK (kind IN ('network','power')), 
	CONSTRAINT ck_incident_source CHECK (source IN ('reported','telemetry')), 
	CONSTRAINT ck_incident_dates CHECK (resolved_at IS NULL OR resolved_at >= opened_at), 
	CONSTRAINT fk_incident_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_incident_tenant_id_institution_id_kind_resolved_at ON infra.incident (tenant_id, institution_id, kind, resolved_at);

CREATE TABLE infra.network_link (
	institution_id BINARY(16) NOT NULL, 
	backhaul VARCHAR(10) NOT NULL, 
	bandwidth_mbps INTEGER NOT NULL, 
	access_points INTEGER NOT NULL, 
	installed_on DATE NOT NULL, 
	retired_on DATE, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	created_by BINARY(16), 
	updated_by BINARY(16), 
	row_version INTEGER NOT NULL, 
	source_system VARCHAR(64), 
	source_ref VARCHAR(128), 
	id BINARY(16) NOT NULL, 
	CONSTRAINT pk_network_link PRIMARY KEY (id), 
	CONSTRAINT ck_network_link_backhaul CHECK (backhaul IN ('fibre','microwave','satellite','mobile')), 
	CONSTRAINT ck_network_link_capacity CHECK (bandwidth_mbps > 0 AND access_points >= 0), 
	CONSTRAINT ck_network_link_dates CHECK (retired_on IS NULL OR retired_on >= installed_on), 
	CONSTRAINT fk_network_link_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_network_link_tenant_id_institution_id_retired_on ON infra.network_link (tenant_id, institution_id, retired_on);

CREATE TABLE infra.power_system (
	institution_id BINARY(16) NOT NULL, 
	pv_watts INTEGER NOT NULL, 
	battery_wh INTEGER NOT NULL, 
	inverter_va INTEGER NOT NULL, 
	installed_on DATE NOT NULL, 
	retired_on DATE, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	created_by BINARY(16), 
	updated_by BINARY(16), 
	row_version INTEGER NOT NULL, 
	source_system VARCHAR(64), 
	source_ref VARCHAR(128), 
	id BINARY(16) NOT NULL, 
	CONSTRAINT pk_power_system PRIMARY KEY (id), 
	CONSTRAINT ck_power_system_capacity CHECK (pv_watts > 0 AND battery_wh >= 0 AND inverter_va > 0), 
	CONSTRAINT ck_power_system_dates CHECK (retired_on IS NULL OR retired_on >= installed_on), 
	CONSTRAINT fk_power_system_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_power_system_tenant_id_institution_id_retired_on ON infra.power_system (tenant_id, institution_id, retired_on);

CREATE TABLE infra.repair_report (
	reference VARCHAR(20) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	category VARCHAR(16) NOT NULL, 
	urgency VARCHAR(10) NOT NULL, 
	location VARCHAR(200) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	description VARCHAR(2000) NOT NULL, 
	observed_at DATETIME(6) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	reported_at DATETIME(6) NOT NULL, 
	assigned_to VARCHAR(120), 
	target_date DATE, 
	completed_at DATETIME(6), 
	closed_at DATETIME(6), 
	history JSON NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	created_by BINARY(16), 
	updated_by BINARY(16), 
	row_version INTEGER NOT NULL, 
	source_system VARCHAR(64), 
	source_ref VARCHAR(128), 
	id BINARY(16) NOT NULL, 
	CONSTRAINT pk_repair_report PRIMARY KEY (id), 
	CONSTRAINT ck_repair_report_category CHECK (category IN ('roof','walls','floor','doors_windows','toilets','water','electrical','furniture','fence','other')), 
	CONSTRAINT ck_repair_report_urgency CHECK (urgency IN ('routine','urgent','emergency')), 
	CONSTRAINT ck_repair_report_status CHECK (status IN ('reported','scheduled','in_progress','completed','verified','declined')), 
	CONSTRAINT uq_repair_report_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT fk_repair_report_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_repair_report_tenant_id_institution_id ON infra.repair_report (tenant_id, institution_id);

CREATE INDEX ix_repair_report_tenant_id_status_reported_at ON infra.repair_report (tenant_id, status, reported_at);

CREATE TABLE infra.site_hour (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	tenant_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	hour DATETIME(6) NOT NULL, 
	link_up_minutes INTEGER NOT NULL, 
	latency_ms INTEGER, 
	grid_minutes INTEGER NOT NULL, 
	solar_minutes INTEGER NOT NULL, 
	battery_minutes INTEGER NOT NULL, 
	battery_soc_min INTEGER, 
	generation_wh INTEGER, 
	load_wh INTEGER, 
	received_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_site_hour PRIMARY KEY (id), 
	CONSTRAINT uq_site_hour_institution_id_hour UNIQUE (institution_id, hour), 
	CONSTRAINT ck_site_hour_link CHECK (link_up_minutes BETWEEN 0 AND 60), 
	CONSTRAINT ck_site_hour_power CHECK (grid_minutes >= 0 AND solar_minutes >= 0 AND battery_minutes >= 0 AND grid_minutes + solar_minutes + battery_minutes <= 60), 
	CONSTRAINT ck_site_hour_soc CHECK (battery_soc_min IS NULL OR battery_soc_min BETWEEN 0 AND 100), 
	CONSTRAINT fk_site_hour_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_site_hour_tenant_id_hour ON infra.site_hour (tenant_id, hour);

CREATE TABLE infra.site_survey (
	institution_id BINARY(16) NOT NULL, 
	surveyed_on DATE NOT NULL, 
	classrooms INTEGER NOT NULL, 
	usable_classrooms INTEGER NOT NULL, 
	learner_devices INTEGER NOT NULL, 
	staff_devices INTEGER NOT NULL, 
	electricity VARCHAR(16) NOT NULL, 
	internet VARCHAR(10) NOT NULL, 
	note VARCHAR(1000), 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	created_by BINARY(16), 
	updated_by BINARY(16), 
	row_version INTEGER NOT NULL, 
	source_system VARCHAR(64), 
	source_ref VARCHAR(128), 
	id BINARY(16) NOT NULL, 
	CONSTRAINT pk_site_survey PRIMARY KEY (id), 
	CONSTRAINT ck_site_survey_electricity CHECK (electricity IN ('none','grid','generator','solar','grid_and_solar')), 
	CONSTRAINT ck_site_survey_internet CHECK (internet IN ('none','mobile','broadband')), 
	CONSTRAINT ck_site_survey_classrooms CHECK (classrooms >= 0 AND usable_classrooms BETWEEN 0 AND classrooms), 
	CONSTRAINT ck_site_survey_devices CHECK (learner_devices >= 0 AND staff_devices >= 0), 
	CONSTRAINT fk_site_survey_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_site_survey_tenant_id_institution_id_surveyed_on ON infra.site_survey (tenant_id, institution_id, surveyed_on);
