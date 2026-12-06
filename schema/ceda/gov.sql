-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS gov;

CREATE TABLE gov.config_setting (
	setting_key VARCHAR(96) NOT NULL, 
	value JSON NOT NULL, 
	locked_below BOOL NOT NULL, 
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
	valid_from DATE NOT NULL, 
	valid_to DATE, 
	CONSTRAINT pk_config_setting PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_config_setting_tenant_id_scope_node_id_setting_key_valid_from ON gov.config_setting (tenant_id, scope_node_id, setting_key, valid_from);

CREATE TABLE gov.inspection_framework (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	code VARCHAR(32) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	authority VARCHAR(200) NOT NULL, 
	version INTEGER NOT NULL, 
	areas JSON NOT NULL, 
	grades JSON NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	created_by BINARY(16), 
	created_at DATETIME(6) NOT NULL, 
	published_at DATETIME(6), 
	CONSTRAINT pk_inspection_framework PRIMARY KEY (id), 
	CONSTRAINT uq_inspection_framework_tenant_id_code_version UNIQUE (tenant_id, code, version), 
	CONSTRAINT ck_inspection_framework_status CHECK (status IN ('draft','published','retired'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE gov.tenant (
	id BINARY(16) NOT NULL, 
	code VARCHAR(32) NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	kind VARCHAR(32) NOT NULL, 
	parent_tenant_id BINARY(16), 
	root_scope_node_id BINARY(16), 
	country VARCHAR(2), 
	residency_region VARCHAR(32) NOT NULL, 
	ownership VARCHAR(16) NOT NULL, 
	time_zone VARCHAR(64) NOT NULL, 
	default_locale VARCHAR(16) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_tenant PRIMARY KEY (id), 
	CONSTRAINT ck_tenant_kind CHECK (kind IN ('global','country','regional','network','institutional')), 
	CONSTRAINT uq_tenant_code UNIQUE (code), 
	CONSTRAINT fk_tenant_parent_tenant_id_tenant FOREIGN KEY(parent_tenant_id) REFERENCES gov.tenant (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE gov.scope_node (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	parent_id BINARY(16), 
	level INTEGER NOT NULL, 
	code VARCHAR(64) NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	local_label VARCHAR(64), 
	path VARCHAR(512) NOT NULL, 
	is_tenant_root BOOL NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_scope_node PRIMARY KEY (id), 
	CONSTRAINT uq_scope_node_tenant_id_code UNIQUE (tenant_id, code), 
	CONSTRAINT ck_scope_node_level CHECK (level BETWEEN 1 AND 9), 
	CONSTRAINT fk_scope_node_tenant_id_tenant FOREIGN KEY(tenant_id) REFERENCES gov.tenant (id), 
	CONSTRAINT fk_scope_node_parent_id_scope_node FOREIGN KEY(parent_id) REFERENCES gov.scope_node (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_scope_node_tenant_id_path ON gov.scope_node (tenant_id, path);

CREATE TABLE gov.inspection (
	institution_id BINARY(16) NOT NULL, 
	framework_id BINARY(16) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	follows_id BINARY(16), 
	planned_start DATE NOT NULL, 
	planned_end DATE NOT NULL, 
	lead_user_id BINARY(16) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	overall_grade VARCHAR(16), 
	summary VARCHAR(4000), 
	started_at DATETIME(6), 
	submitted_at DATETIME(6), 
	published_at DATETIME(6), 
	cancelled_reason VARCHAR(500), 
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
	CONSTRAINT pk_inspection PRIMARY KEY (id), 
	CONSTRAINT ck_inspection_kind CHECK (kind IN ('full','focused','follow_up')), 
	CONSTRAINT ck_inspection_status CHECK (status IN ('planned','in_progress','submitted','published','cancelled')), 
	CONSTRAINT ck_inspection_dates CHECK (planned_end >= planned_start), 
	CONSTRAINT ck_inspection_follow_up CHECK (kind <> 'follow_up' OR follows_id IS NOT NULL), 
	CONSTRAINT fk_inspection_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_inspection_framework_id_inspection_framework FOREIGN KEY(framework_id) REFERENCES gov.inspection_framework (id), 
	CONSTRAINT fk_inspection_follows_id_inspection FOREIGN KEY(follows_id) REFERENCES gov.inspection (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_inspection_tenant_id_institution_id_status ON gov.inspection (tenant_id, institution_id, status);

CREATE INDEX ix_inspection_tenant_id_lead_user_id_status ON gov.inspection (tenant_id, lead_user_id, status);

CREATE TABLE gov.policy_rule (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	owner_scope_id BINARY(16) NOT NULL, 
	rule_key VARCHAR(32) NOT NULL, 
	domain VARCHAR(32) NOT NULL, 
	title VARCHAR(255) NOT NULL, 
	expression TEXT NOT NULL, 
	parameters JSON NOT NULL, 
	strictness JSON NOT NULL, 
	test_cases JSON NOT NULL, 
	mandatory_below BOOL NOT NULL, 
	version INTEGER NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	valid_from DATE NOT NULL, 
	valid_to DATE, 
	published_at DATETIME(6), 
	published_by BINARY(16), 
	CONSTRAINT pk_policy_rule PRIMARY KEY (id), 
	CONSTRAINT uq_policy_rule_tenant_id_owner_scope_id_rule_key_version UNIQUE (tenant_id, owner_scope_id, rule_key, version), 
	CONSTRAINT ck_policy_rule_status CHECK (status IN ('draft','published','withdrawn','superseded')), 
	CONSTRAINT fk_policy_rule_owner_scope_id_scope_node FOREIGN KEY(owner_scope_id) REFERENCES gov.scope_node (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE gov.scope_closure (
	ancestor_id BINARY(16) NOT NULL, 
	descendant_id BINARY(16) NOT NULL, 
	depth INTEGER NOT NULL, 
	CONSTRAINT pk_scope_closure PRIMARY KEY (ancestor_id, descendant_id), 
	CONSTRAINT fk_scope_closure_ancestor_id_scope_node FOREIGN KEY(ancestor_id) REFERENCES gov.scope_node (id), 
	CONSTRAINT fk_scope_closure_descendant_id_scope_node FOREIGN KEY(descendant_id) REFERENCES gov.scope_node (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_scope_closure_descendant_id_ancestor_id ON gov.scope_closure (descendant_id, ancestor_id);

CREATE TABLE gov.inspection_evidence (
	inspection_id BINARY(16) NOT NULL, 
	area_code VARCHAR(16) NOT NULL, 
	note VARCHAR(2000) NOT NULL, 
	latitude FLOAT, 
	longitude FLOAT, 
	captured_at DATETIME(6) NOT NULL, 
	content_sha256 VARCHAR(64) NOT NULL, 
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
	CONSTRAINT pk_inspection_evidence PRIMARY KEY (id), 
	CONSTRAINT ck_inspection_evidence_lat CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90), 
	CONSTRAINT ck_inspection_evidence_lon CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180), 
	CONSTRAINT fk_inspection_evidence_inspection_id_inspection FOREIGN KEY(inspection_id) REFERENCES gov.inspection (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_inspection_evidence_tenant_id_inspection_id ON gov.inspection_evidence (tenant_id, inspection_id);

CREATE TABLE gov.inspection_finding (
	inspection_id BINARY(16) NOT NULL, 
	area_code VARCHAR(16) NOT NULL, 
	judgement VARCHAR(16) NOT NULL, 
	note VARCHAR(2000) NOT NULL, 
	severity VARCHAR(8) NOT NULL, 
	required_action VARCHAR(1000), 
	due_on DATE, 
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
	CONSTRAINT pk_inspection_finding PRIMARY KEY (id), 
	CONSTRAINT uq_inspection_finding_inspection_id_area_code UNIQUE (inspection_id, area_code), 
	CONSTRAINT ck_inspection_finding_severity CHECK (severity IN ('none','minor','major','critical')), 
	CONSTRAINT ck_inspection_finding_action CHECK (severity = 'none' OR (required_action IS NOT NULL AND due_on IS NOT NULL)), 
	CONSTRAINT fk_inspection_finding_inspection_id_inspection FOREIGN KEY(inspection_id) REFERENCES gov.inspection (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE gov.improvement_action (
	finding_id BINARY(16) NOT NULL, 
	inspection_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	area_code VARCHAR(16) NOT NULL, 
	severity VARCHAR(8) NOT NULL, 
	required_action VARCHAR(1000) NOT NULL, 
	due_on DATE NOT NULL, 
	owner VARCHAR(120), 
	status VARCHAR(8) NOT NULL, 
	response VARCHAR(2000), 
	done_at DATETIME(6), 
	done_by BINARY(16), 
	verified_at DATETIME(6), 
	verified_by BINARY(16), 
	verify_note VARCHAR(1000), 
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
	CONSTRAINT pk_improvement_action PRIMARY KEY (id), 
	CONSTRAINT uq_improvement_action_finding_id UNIQUE (finding_id), 
	CONSTRAINT ck_improvement_action_status CHECK (status IN ('open','done','verified')), 
	CONSTRAINT fk_improvement_action_finding_id_inspection_finding FOREIGN KEY(finding_id) REFERENCES gov.inspection_finding (id), 
	CONSTRAINT fk_improvement_action_inspection_id_inspection FOREIGN KEY(inspection_id) REFERENCES gov.inspection (id), 
	CONSTRAINT fk_improvement_action_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_improvement_action_tenant_id_institution_id_status ON gov.improvement_action (tenant_id, institution_id, status);
