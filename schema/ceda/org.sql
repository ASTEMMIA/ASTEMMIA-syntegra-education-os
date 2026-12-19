-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS org;

CREATE TABLE org.army_event (
	entity VARCHAR(10) NOT NULL, 
	entity_id BINARY(16) NOT NULL, 
	action VARCHAR(24) NOT NULL, 
	at DATETIME(6) NOT NULL, 
	`by` BINARY(16), 
	note VARCHAR(500), 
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
	CONSTRAINT pk_army_event PRIMARY KEY (id), 
	CONSTRAINT ck_army_event_entity CHECK (entity IN ('person', 'ward', 'rule', 'concession', 'posting', 'sitting', 'intake'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_army_event_tenant_id_entity_entity_id ON org.army_event (tenant_id, entity, entity_id);

CREATE TABLE org.education_body (
	id BINARY(16) NOT NULL, 
	code VARCHAR(24) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	scope VARCHAR(16) NOT NULL, 
	countries JSON NOT NULL, 
	roles JSON NOT NULL, 
	covers JSON NOT NULL, 
	examinations JSON NOT NULL, 
	note VARCHAR(500), 
	catalogue VARCHAR(32) NOT NULL, 
	active BOOL NOT NULL, 
	CONSTRAINT pk_education_body PRIMARY KEY (id), 
	CONSTRAINT ck_education_body_scope CHECK (scope IN ('international','regional','national','state')), 
	CONSTRAINT uq_education_body_code UNIQUE (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE org.naec_course (
	code VARCHAR(20) NOT NULL, 
	title VARCHAR(160) NOT NULL, 
	category VARCHAR(12) NOT NULL, 
	course_for VARCHAR(8) NOT NULL, 
	weeks INTEGER NOT NULL, 
	pass_mark INTEGER NOT NULL, 
	verification VARCHAR(12) NOT NULL, 
	note VARCHAR(500), 
	active BOOL NOT NULL, 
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
	CONSTRAINT pk_naec_course PRIMARY KEY (id), 
	CONSTRAINT uq_naec_course_tenant_id_code UNIQUE (tenant_id, code), 
	CONSTRAINT ck_naec_course_course_for CHECK (course_for IN ('officers', 'soldiers', 'all')), 
	CONSTRAINT ck_naec_course_pass_mark CHECK (pass_mark BETWEEN 0 AND 100), 
	CONSTRAINT ck_naec_course_verification CHECK (verification IN ('confirmed', 'to_confirm'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE org.institution (
	institution_code VARCHAR(20) NOT NULL, 
	government_code VARCHAR(40), 
	name VARCHAR(200) NOT NULL, 
	name_key VARCHAR(200) NOT NULL, 
	parent_scope_id BINARY(16) NOT NULL, 
	location VARCHAR(64) NOT NULL, 
	location_key VARCHAR(64) NOT NULL, 
	institution_type VARCHAR(24) NOT NULL, 
	ownership VARCHAR(8) NOT NULL, 
	managing_body VARCHAR(64), 
	status VARCHAR(8) NOT NULL, 
	town VARCHAR(100), 
	address_line1 VARCHAR(255), 
	address_line2 VARCHAR(255), 
	postcode VARCHAR(16), 
	phone VARCHAR(20), 
	email VARCHAR(254), 
	latitude NUMERIC(9, 6), 
	longitude NUMERIC(9, 6), 
	head_person_id BINARY(16), 
	own_tenant_id BINARY(16), 
	proprietor_name VARCHAR(200), 
	operational_institution_id BINARY(16), 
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
	CONSTRAINT pk_institution PRIMARY KEY (id), 
	CONSTRAINT uq_institution_tenant_id_institution_code UNIQUE (tenant_id, institution_code), 
	CONSTRAINT uq_institution_tenant_id_government_code UNIQUE (tenant_id, government_code), 
	CONSTRAINT uq_institution_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT uq_institution_tenant_id_parent_scope_id_location_key_name_key UNIQUE (tenant_id, parent_scope_id, location_key, name_key), 
	CONSTRAINT ck_institution_ownership CHECK (ownership IN ('public','private')), 
	CONSTRAINT ck_institution_institution_type CHECK (institution_type IN ('school','university','polytechnic','college_of_education','technical_college','college_of_health','other_tertiary','adult_learning_centre')), 
	CONSTRAINT ck_institution_status CHECK (status IN ('active','closed')), 
	CONSTRAINT fk_institution_head_person_id_person FOREIGN KEY(head_person_id) REFERENCES mdm.person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_institution_tenant_id_location_key ON org.institution (tenant_id, location_key);

CREATE INDEX ix_institution_tenant_id_parent_scope_id ON org.institution (tenant_id, parent_scope_id);

CREATE INDEX ix_institution_tenant_id_postcode ON org.institution (tenant_id, postcode);

CREATE TABLE org.private_provider (
	reference VARCHAR(20) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	cac_number VARCHAR(20), 
	contact_name VARCHAR(200) NOT NULL, 
	email VARCHAR(254) NOT NULL, 
	phone VARCHAR(20) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	user_id BINARY(16), 
	email_token_hash BINARY(32), 
	email_token_expires_at DATETIME(6), 
	verification_sends INTEGER NOT NULL, 
	last_verification_sent_at DATETIME(6), 
	verified_at DATETIME(6), 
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
	CONSTRAINT pk_private_provider PRIMARY KEY (id), 
	CONSTRAINT uq_private_provider_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT uq_private_provider_tenant_id_email UNIQUE (tenant_id, email), 
	CONSTRAINT uq_private_provider_email_token_hash UNIQUE (email_token_hash), 
	CONSTRAINT ck_private_provider_kind CHECK (kind IN ('proprietor','organisation','individual')), 
	CONSTRAINT ck_private_provider_status CHECK (status IN ('pending','active','suspended')), 
	CONSTRAINT fk_private_provider_user_id_app_user FOREIGN KEY(user_id) REFERENCES iam.app_user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE org.service_person (
	army_number VARCHAR(20) NOT NULL, 
	rank_code VARCHAR(12) NOT NULL, 
	rank_group VARCHAR(8) NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	unit VARCHAR(120) NOT NULL, 
	formation VARCHAR(80) NOT NULL, 
	service_status VARCHAR(10) NOT NULL, 
	killed_in_service BOOL NOT NULL, 
	person_id BINARY(16), 
	demo BOOL NOT NULL, 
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
	CONSTRAINT pk_service_person PRIMARY KEY (id), 
	CONSTRAINT uq_service_person_tenant_id_army_number UNIQUE (tenant_id, army_number), 
	CONSTRAINT ck_service_person_service_status CHECK (service_status IN ('serving', 'retired', 'deceased', 'discharged')), 
	CONSTRAINT ck_service_person_rank_group CHECK (rank_group IN ('officers', 'soldiers')), 
	CONSTRAINT fk_service_person_person_id_person FOREIGN KEY(person_id) REFERENCES mdm.person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_service_person_tenant_id_person_id ON org.service_person (tenant_id, person_id);

CREATE TABLE org.custom_field (
	institution_id BINARY(16) NOT NULL, 
	entity VARCHAR(8) NOT NULL, 
	code VARCHAR(40) NOT NULL, 
	label VARCHAR(80) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	choices JSON, 
	required BOOL NOT NULL, 
	`sensitive` BOOL NOT NULL, 
	position INTEGER NOT NULL, 
	active BOOL NOT NULL, 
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
	CONSTRAINT pk_custom_field PRIMARY KEY (id), 
	CONSTRAINT uq_custom_field_institution_id_entity_code UNIQUE (institution_id, entity, code), 
	CONSTRAINT ck_custom_field_entity CHECK (entity IN ('learner','staff')), 
	CONSTRAINT ck_custom_field_kind CHECK (kind IN ('text','number','date','yesno','choice')), 
	CONSTRAINT fk_custom_field_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_custom_field_tenant_id_institution_id_entity_active ON org.custom_field (tenant_id, institution_id, entity, active);

CREATE TABLE org.institution_body_link (
	institution_id BINARY(16) NOT NULL, 
	body_id BINARY(16) NOT NULL, 
	link_type VARCHAR(20) NOT NULL, 
	exam_code VARCHAR(24), 
	reference VARCHAR(40), 
	status VARCHAR(12) NOT NULL, 
	valid_from DATE, 
	valid_to DATE, 
	note VARCHAR(255), 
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
	CONSTRAINT pk_institution_body_link PRIMARY KEY (id), 
	CONSTRAINT uq_institution_body_link_body_id_link_type_exam_code_reference UNIQUE (body_id, link_type, exam_code, reference), 
	CONSTRAINT ck_institution_body_link_link_type CHECK (link_type IN ('exam_centre','admissions_code','accreditation','approval','beneficiary')), 
	CONSTRAINT ck_institution_body_link_status CHECK (status IN ('active','provisional','suspended','withdrawn')), 
	CONSTRAINT fk_institution_body_link_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_institution_body_link_body_id_education_body FOREIGN KEY(body_id) REFERENCES org.education_body (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_institution_body_link_tenant_id_institution_id ON org.institution_body_link (tenant_id, institution_id);

CREATE TABLE org.institution_level (
	institution_id BINARY(16) NOT NULL, 
	level VARCHAR(16) NOT NULL, 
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
	CONSTRAINT pk_institution_level PRIMARY KEY (id), 
	CONSTRAINT uq_institution_level_tenant_id_institution_id_level UNIQUE (tenant_id, institution_id, level), 
	CONSTRAINT ck_institution_level_level CHECK (level IN ('eccde','primary','jss','sss','tvet','nce','nd','hnd','degree','postgraduate','adult')), 
	CONSTRAINT fk_institution_level_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE org.military_school (
	institution_id BINARY(16) NOT NULL, 
	school_type VARCHAR(8) NOT NULL, 
	provider VARCHAR(8) NOT NULL, 
	formation VARCHAR(80) NOT NULL, 
	barracks VARCHAR(120), 
	state VARCHAR(30) NOT NULL, 
	lga VARCHAR(80) NOT NULL, 
	boarding VARCHAR(16) NOT NULL, 
	gender VARCHAR(6) NOT NULL, 
	emphasis VARCHAR(10) NOT NULL, 
	model_school BOOL NOT NULL, 
	verification VARCHAR(12) NOT NULL DEFAULT 'confirmed', 
	verification_note VARCHAR(500), 
	sources TEXT, 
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
	CONSTRAINT pk_military_school PRIMARY KEY (id), 
	CONSTRAINT uq_military_school_tenant_id_institution_id UNIQUE (tenant_id, institution_id), 
	CONSTRAINT ck_military_school_school_type CHECK (school_type IN ('CCS', 'NAPS', 'ACS', 'NAOWA', 'CSS', 'CSSS', 'CSTS', 'CDSS', 'VOC', 'NMS', 'AEC', 'NACOE', 'NATI', 'NAU', 'ACAD', 'TRG', 'MED')), 
	CONSTRAINT ck_military_school_provider CHECK (provider IN ('army', 'naowa', 'defence')), 
	CONSTRAINT ck_military_school_boarding CHECK (boarding IN ('day', 'boarding', 'day_and_boarding')), 
	CONSTRAINT ck_military_school_gender CHECK (gender IN ('mixed', 'boys', 'girls')), 
	CONSTRAINT ck_military_school_emphasis CHECK (emphasis IN ('general', 'science', 'technical', 'military')), 
	CONSTRAINT ck_military_school_verification CHECK (verification IN ('confirmed', 'to_confirm')), 
	CONSTRAINT fk_military_school_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE org.nacoe_programme (
	institution_id BINARY(16) NOT NULL, 
	code VARCHAR(20) NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	award VARCHAR(20) NOT NULL, 
	level VARCHAR(6) NOT NULL, 
	years INTEGER NOT NULL, 
	affiliate VARCHAR(160), 
	verification VARCHAR(12) NOT NULL, 
	active BOOL NOT NULL, 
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
	CONSTRAINT pk_nacoe_programme PRIMARY KEY (id), 
	CONSTRAINT uq_nacoe_programme_tenant_id_institution_id_code UNIQUE (tenant_id, institution_id, code), 
	CONSTRAINT ck_nacoe_programme_level CHECK (level IN ('nce', 'degree')), 
	CONSTRAINT ck_nacoe_programme_verification CHECK (verification IN ('confirmed', 'to_confirm')), 
	CONSTRAINT fk_nacoe_programme_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE org.naec_sitting (
	course_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	name VARCHAR(40) NOT NULL, 
	starts_on DATE NOT NULL, 
	ends_on DATE NOT NULL, 
	capacity INTEGER NOT NULL, 
	status VARCHAR(6) NOT NULL, 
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
	CONSTRAINT pk_naec_sitting PRIMARY KEY (id), 
	CONSTRAINT uq_naec_sitting_tenant_id_course_id_name UNIQUE (tenant_id, course_id, name), 
	CONSTRAINT ck_naec_sitting_status CHECK (status IN ('open', 'closed')), 
	CONSTRAINT fk_naec_sitting_course_id_naec_course FOREIGN KEY(course_id) REFERENCES org.naec_course (id), 
	CONSTRAINT fk_naec_sitting_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_naec_sitting_tenant_id_institution_id ON org.naec_sitting (tenant_id, institution_id);

CREATE TABLE org.posting_order (
	sponsor_id BINARY(16) NOT NULL, 
	order_ref VARCHAR(60) NOT NULL, 
	from_formation VARCHAR(80) NOT NULL, 
	from_unit VARCHAR(120) NOT NULL, 
	to_formation VARCHAR(80) NOT NULL, 
	to_unit VARCHAR(120) NOT NULL, 
	to_state VARCHAR(30), 
	effective_on DATE NOT NULL, 
	reason VARCHAR(255) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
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
	CONSTRAINT pk_posting_order PRIMARY KEY (id), 
	CONSTRAINT uq_posting_order_tenant_id_order_ref_sponsor_id UNIQUE (tenant_id, order_ref, sponsor_id), 
	CONSTRAINT ck_posting_order_status CHECK (status IN ('recorded', 'actioned', 'cancelled')), 
	CONSTRAINT fk_posting_order_sponsor_id_service_person FOREIGN KEY(sponsor_id) REFERENCES org.service_person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_posting_order_tenant_id_sponsor_id ON org.posting_order (tenant_id, sponsor_id);

CREATE TABLE org.provider_administrator (
	provider_id BINARY(16) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	email VARCHAR(254) NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	user_id BINARY(16), 
	invited_by BINARY(16), 
	invited_at DATETIME(6) NOT NULL, 
	invite_token_hash BINARY(32), 
	invite_expires_at DATETIME(6), 
	accepted_at DATETIME(6), 
	removed_by BINARY(16), 
	removed_at DATETIME(6), 
	removal_reason VARCHAR(300), 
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
	CONSTRAINT pk_provider_administrator PRIMARY KEY (id), 
	CONSTRAINT uq_provider_administrator_invite_token_hash UNIQUE (invite_token_hash), 
	CONSTRAINT ck_provider_administrator_status CHECK (status IN ('invited','active','removed')), 
	CONSTRAINT fk_provider_administrator_provider_id_private_provider FOREIGN KEY(provider_id) REFERENCES org.private_provider (id), 
	CONSTRAINT fk_provider_administrator_user_id_app_user FOREIGN KEY(user_id) REFERENCES iam.app_user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_provider_administrator_tenant_id_email ON org.provider_administrator (tenant_id, email);

CREATE INDEX ix_provider_administrator_tenant_id_provider_id_status ON org.provider_administrator (tenant_id, provider_id, status);

CREATE TABLE org.registration_application (
	reference VARCHAR(20) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	regulator_code VARCHAR(64) NOT NULL, 
	details JSON NOT NULL, 
	name_key VARCHAR(200) NOT NULL, 
	location_key VARCHAR(64) NOT NULL, 
	proprietor_name VARCHAR(200) NOT NULL, 
	proprietor_email VARCHAR(254) NOT NULL, 
	proprietor_phone VARCHAR(20) NOT NULL, 
	cac_number VARCHAR(20), 
	history JSON NOT NULL, 
	email_verified_at DATETIME(6), 
	email_token_hash BINARY(32), 
	email_token_expires_at DATETIME(6), 
	verification_sends INTEGER NOT NULL, 
	last_verification_sent_at DATETIME(6), 
	decision_note VARCHAR(1000), 
	institution_id BINARY(16), 
	provider_id BINARY(16), 
	stage_due_at DATETIME(6), 
	info_request VARCHAR(1000), 
	info_requested_at DATETIME(6), 
	fee_minor INTEGER, 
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
	CONSTRAINT pk_registration_application PRIMARY KEY (id), 
	CONSTRAINT uq_registration_application_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT ck_registration_application_status CHECK (status IN ('submitted','under_review','site_inspection','approved','rejected')), 
	CONSTRAINT fk_registration_application_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_registration_application_provider_id_private_provider FOREIGN KEY(provider_id) REFERENCES org.private_provider (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_registration_application_tenant_id_location_key_name_key ON org.registration_application (tenant_id, location_key, name_key);

CREATE INDEX ix_registration_application_tenant_id_status ON org.registration_application (tenant_id, status);

CREATE TABLE org.saved_list (
	institution_id BINARY(16) NOT NULL, 
	owner_user_id BINARY(16) NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	criteria JSON, 
	shared BOOL NOT NULL, 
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
	CONSTRAINT pk_saved_list PRIMARY KEY (id), 
	CONSTRAINT ck_saved_list_kind CHECK (kind IN ('static','filter')), 
	CONSTRAINT fk_saved_list_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_saved_list_tenant_id_institution_id_owner_user_id ON org.saved_list (tenant_id, institution_id, owner_user_id);

CREATE TABLE org.terminology (
	institution_id BINARY(16) NOT NULL, 
	term VARCHAR(24) NOT NULL, 
	label VARCHAR(40) NOT NULL, 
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
	CONSTRAINT pk_terminology PRIMARY KEY (id), 
	CONSTRAINT uq_terminology_institution_id_term UNIQUE (institution_id, term), 
	CONSTRAINT fk_terminology_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE org.application_document (
	application_id BINARY(16) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	filename VARCHAR(120) NOT NULL, 
	mime VARCHAR(64) NOT NULL, 
	size INTEGER NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	blob_key VARCHAR(200) NOT NULL, 
	scan_status VARCHAR(8) NOT NULL, 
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
	CONSTRAINT pk_application_document PRIMARY KEY (id), 
	CONSTRAINT ck_application_document_kind CHECK (kind IN ('cac_certificate','premises','safety','other')), 
	CONSTRAINT ck_application_document_scan_status CHECK (scan_status IN ('clean','pending','infected')), 
	CONSTRAINT fk_application_document_application_id_registration_application FOREIGN KEY(application_id) REFERENCES org.registration_application (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_application_document_tenant_id_application_id ON org.application_document (tenant_id, application_id);

CREATE TABLE org.custom_value (
	field_id BINARY(16) NOT NULL, 
	subject_id BINARY(16) NOT NULL, 
	value VARCHAR(500) NOT NULL, 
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
	CONSTRAINT pk_custom_value PRIMARY KEY (id), 
	CONSTRAINT uq_custom_value_field_id_subject_id UNIQUE (field_id, subject_id), 
	CONSTRAINT fk_custom_value_field_id_custom_field FOREIGN KEY(field_id) REFERENCES org.custom_field (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_custom_value_tenant_id_subject_id ON org.custom_value (tenant_id, subject_id);

CREATE TABLE org.nacoe_intake (
	programme_id BINARY(16) NOT NULL, 
	session_id BINARY(16) NOT NULL, 
	quota INTEGER NOT NULL, 
	status VARCHAR(6) NOT NULL, 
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
	CONSTRAINT pk_nacoe_intake PRIMARY KEY (id), 
	CONSTRAINT uq_nacoe_intake_tenant_id_programme_id_session_id UNIQUE (tenant_id, programme_id, session_id), 
	CONSTRAINT ck_nacoe_intake_status CHECK (status IN ('open', 'closed')), 
	CONSTRAINT fk_nacoe_intake_programme_id_nacoe_programme FOREIGN KEY(programme_id) REFERENCES org.nacoe_programme (id), 
	CONSTRAINT fk_nacoe_intake_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_nacoe_intake_tenant_id_session_id ON org.nacoe_intake (tenant_id, session_id);

CREATE TABLE org.naec_enrolment (
	sitting_id BINARY(16) NOT NULL, 
	person_id BINARY(16) NOT NULL, 
	result VARCHAR(9) NOT NULL, 
	score INTEGER, 
	remarks VARCHAR(255), 
	recorded_by BINARY(16), 
	recorded_at DATETIME(6), 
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
	CONSTRAINT pk_naec_enrolment PRIMARY KEY (id), 
	CONSTRAINT uq_naec_enrolment_tenant_id_sitting_id_person_id UNIQUE (tenant_id, sitting_id, person_id), 
	CONSTRAINT ck_naec_enrolment_result CHECK (result IN ('enrolled', 'passed', 'failed', 'withdrawn')), 
	CONSTRAINT ck_naec_enrolment_score CHECK (score IS NULL OR score BETWEEN 0 AND 100), 
	CONSTRAINT fk_naec_enrolment_sitting_id_naec_sitting FOREIGN KEY(sitting_id) REFERENCES org.naec_sitting (id), 
	CONSTRAINT fk_naec_enrolment_person_id_service_person FOREIGN KEY(person_id) REFERENCES org.service_person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_naec_enrolment_tenant_id_person_id ON org.naec_enrolment (tenant_id, person_id);

CREATE TABLE org.saved_list_member (
	list_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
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
	CONSTRAINT pk_saved_list_member PRIMARY KEY (id), 
	CONSTRAINT uq_saved_list_member_list_id_learner_id UNIQUE (list_id, learner_id), 
	CONSTRAINT fk_saved_list_member_list_id_saved_list FOREIGN KEY(list_id) REFERENCES org.saved_list (id), 
	CONSTRAINT fk_saved_list_member_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
