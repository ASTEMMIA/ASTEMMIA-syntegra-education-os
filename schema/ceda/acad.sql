-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS acad;

CREATE TABLE acad.academic_period (
	kind VARCHAR(10) NOT NULL, 
	name VARCHAR(40) NOT NULL, 
	parent_id BINARY(16), 
	seq INTEGER NOT NULL, 
	starts_on DATE NOT NULL, 
	ends_on DATE NOT NULL, 
	status VARCHAR(8) NOT NULL, 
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
	CONSTRAINT pk_academic_period PRIMARY KEY (id), 
	CONSTRAINT uq_academic_period_tenant_id_scope_node_id_kind_name_parent_id UNIQUE (tenant_id, scope_node_id, kind, name, parent_id), 
	CONSTRAINT uq_academic_period_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT ck_academic_period_kind CHECK (kind IN ('session','term','semester')), 
	CONSTRAINT ck_academic_period_status CHECK (status IN ('planned','current','closed')), 
	CONSTRAINT ck_academic_period_dates CHECK (ends_on > starts_on), 
	CONSTRAINT fk_academic_period_parent_id_academic_period FOREIGN KEY(parent_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_academic_period_tenant_id_parent_id ON acad.academic_period (tenant_id, parent_id);

CREATE TABLE acad.applicant_account (
	email VARCHAR(254) NOT NULL, 
	phone VARCHAR(20), 
	last_sign_in_at DATETIME(6), 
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
	CONSTRAINT pk_applicant_account PRIMARY KEY (id), 
	CONSTRAINT uq_applicant_account_tenant_id_email UNIQUE (tenant_id, email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.appraisal_cycle (
	name VARCHAR(100) NOT NULL, 
	period_start DATE NOT NULL, 
	period_end DATE NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	criteria JSON NOT NULL, 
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
	CONSTRAINT pk_appraisal_cycle PRIMARY KEY (id), 
	CONSTRAINT uq_appraisal_cycle_tenant_id_scope_node_id_name UNIQUE (tenant_id, scope_node_id, name), 
	CONSTRAINT ck_appraisal_cycle_status CHECK (status IN ('open','closed')), 
	CONSTRAINT ck_appraisal_cycle_period CHECK (period_end >= period_start)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.assessment_policy (
	group_code VARCHAR(8) NOT NULL, 
	rules JSON NOT NULL, 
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
	CONSTRAINT pk_assessment_policy PRIMARY KEY (id), 
	CONSTRAINT uq_assessment_policy_tenant_id_scope_node_id_group_code UNIQUE (tenant_id, scope_node_id, group_code), 
	CONSTRAINT ck_assessment_policy_group_code CHECK (group_code IN ('basic','senior','nbte','nuc'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.certificate_verification (
	certificate_no VARCHAR(40) NOT NULL, 
	certificate_id BINARY(16), 
	via VARCHAR(10) NOT NULL, 
	outcome VARCHAR(10) NOT NULL, 
	checked_at DATETIME(6) NOT NULL, 
	client_hash BINARY(32) NOT NULL, 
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
	CONSTRAINT pk_certificate_verification PRIMARY KEY (id), 
	CONSTRAINT ck_certificate_verification_via CHECK (via IN ('page','api','credential')), 
	CONSTRAINT ck_certificate_verification_outcome CHECK (outcome IN ('valid','revoked','superseded','not_found','invalid','limited'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_certificate_verification_tenant_id_certificate_id ON acad.certificate_verification (tenant_id, certificate_id);

CREATE INDEX ix_certificate_verification_tenant_id_client_hash_checked_at ON acad.certificate_verification (tenant_id, client_hash, checked_at);

CREATE TABLE acad.compliance_run (
	on_date DATE NOT NULL, 
	kind VARCHAR(9) NOT NULL, 
	by_user BINARY(16), 
	institutions INTEGER NOT NULL, 
	classes INTEGER NOT NULL, 
	score INTEGER, 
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
	CONSTRAINT pk_compliance_run PRIMARY KEY (id), 
	CONSTRAINT uq_compliance_run_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT ck_compliance_run_kind CHECK (kind IN ('on_demand','scheduled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_compliance_run_tenant_id_scope_node_id_created_at ON acad.compliance_run (tenant_id, scope_node_id, created_at);

CREATE TABLE acad.cpd_programme (
	code VARCHAR(30) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	provider VARCHAR(200) NOT NULL, 
	provider_accredited BOOL NOT NULL, 
	category VARCHAR(24) NOT NULL, 
	mode VARCHAR(14) NOT NULL, 
	audience VARCHAR(200), 
	description VARCHAR(2000), 
	start_date DATE NOT NULL, 
	end_date DATE NOT NULL, 
	venue VARCHAR(200), 
	hours NUMERIC(6, 1) NOT NULL, 
	credit_points INTEGER NOT NULL, 
	capacity INTEGER, 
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
	CONSTRAINT pk_cpd_programme PRIMARY KEY (id), 
	CONSTRAINT uq_cpd_programme_tenant_id_code UNIQUE (tenant_id, code), 
	CONSTRAINT ck_cpd_programme_category CHECK (category IN ('subject_knowledge','pedagogy','ict','leadership','assessment','inclusive_education','safeguarding','early_years','literacy_numeracy','wellbeing','other')), 
	CONSTRAINT ck_cpd_programme_mode CHECK (mode IN ('in_person','online','blended','school_based')), 
	CONSTRAINT ck_cpd_programme_status CHECK (status IN ('planned','open','closed','completed','cancelled')), 
	CONSTRAINT ck_cpd_programme_dates CHECK (end_date >= start_date), 
	CONSTRAINT ck_cpd_programme_points CHECK (credit_points >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.curriculum (
	code VARCHAR(24) NOT NULL, 
	name VARCHAR(150) NOT NULL, 
	authority VARCHAR(150) NOT NULL, 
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
	CONSTRAINT pk_curriculum PRIMARY KEY (id), 
	CONSTRAINT uq_curriculum_tenant_id_code UNIQUE (tenant_id, code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.qualification (
	code VARCHAR(16) NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	year_code VARCHAR(4), 
	description VARCHAR(1000) NOT NULL, 
	rules JSON NOT NULL, 
	status VARCHAR(8) NOT NULL, 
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
	CONSTRAINT pk_qualification PRIMARY KEY (id), 
	CONSTRAINT uq_qualification_tenant_id_code UNIQUE (tenant_id, code), 
	CONSTRAINT ck_qualification_kind CHECK (kind IN ('certificate','micro_credential')), 
	CONSTRAINT ck_qualification_status CHECK (status IN ('active','retired')), 
	CONSTRAINT ck_qualification_year_code CHECK (kind = 'micro_credential' OR year_code IN ('P5','P6','JSS3','SSS3'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.reissue_application (
	reference VARCHAR(20) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	full_name VARCHAR(200) NOT NULL, 
	date_of_birth DATE NOT NULL, 
	email VARCHAR(254) NOT NULL, 
	phone VARCHAR(20) NOT NULL, 
	reason VARCHAR(10) NOT NULL, 
	circumstances VARCHAR(1000) NOT NULL, 
	certificate_no_given VARCHAR(24), 
	nin_enc VARBINARY(255) NOT NULL, 
	nin_hmac BINARY(32) NOT NULL, 
	nin_suffix VARCHAR(4) NOT NULL, 
	bvn_enc VARBINARY(255), 
	bvn_hmac BINARY(32), 
	token_hash BINARY(32) NOT NULL, 
	code_hash BINARY(32), 
	code_expires_at DATETIME(6), 
	code_attempts INTEGER NOT NULL, 
	email_confirmed_at DATETIME(6), 
	client_hash BINARY(32) NOT NULL, 
	documents JSON NOT NULL, 
	checks JSON NOT NULL, 
	learner_id BINARY(16), 
	certificate_id BINARY(16), 
	candidates JSON NOT NULL, 
	fee_minor INTEGER, 
	payment_ref VARCHAR(40), 
	paid_at DATETIME(6), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(500), 
	request_id BINARY(16), 
	new_certificate_id BINARY(16), 
	issued_at DATETIME(6), 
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
	CONSTRAINT pk_reissue_application PRIMARY KEY (id), 
	CONSTRAINT ck_reissue_application_status CHECK (status IN ('unconfirmed','choose','review','payment','paid','issued','rejected','refused','expired')), 
	CONSTRAINT ck_reissue_application_reason CHECK (reason IN ('lost','misplaced')), 
	CONSTRAINT uq_reissue_application_tenant_id_reference UNIQUE (tenant_id, reference)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_reissue_application_status_updated_at ON acad.reissue_application (status, updated_at);

CREATE INDEX ix_reissue_application_tenant_id_nin_hmac ON acad.reissue_application (tenant_id, nin_hmac);

CREATE INDEX ix_reissue_application_tenant_id_status ON acad.reissue_application (tenant_id, status);

CREATE TABLE acad.applicant_code (
	account_id BINARY(16) NOT NULL, 
	code_hash VARCHAR(64) NOT NULL, 
	expires_at DATETIME(6) NOT NULL, 
	attempts INTEGER NOT NULL, 
	used_at DATETIME(6), 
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
	CONSTRAINT pk_applicant_code PRIMARY KEY (id), 
	CONSTRAINT fk_applicant_code_account_id_applicant_account FOREIGN KEY(account_id) REFERENCES acad.applicant_account (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_applicant_code_account_id_expires_at ON acad.applicant_code (account_id, expires_at);

CREATE TABLE acad.applicant_session (
	account_id BINARY(16) NOT NULL, 
	token_hash VARCHAR(64) NOT NULL, 
	expires_at DATETIME(6) NOT NULL, 
	revoked_at DATETIME(6), 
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
	CONSTRAINT pk_applicant_session PRIMARY KEY (id), 
	CONSTRAINT uq_applicant_session_token_hash UNIQUE (token_hash), 
	CONSTRAINT fk_applicant_session_account_id_applicant_account FOREIGN KEY(account_id) REFERENCES acad.applicant_account (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.curriculum_version (
	curriculum_id BINARY(16) NOT NULL, 
	version INTEGER NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	note VARCHAR(1000), 
	published_at DATETIME(6), 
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
	CONSTRAINT pk_curriculum_version PRIMARY KEY (id), 
	CONSTRAINT uq_curriculum_version_tenant_id_curriculum_id_version UNIQUE (tenant_id, curriculum_id, version), 
	CONSTRAINT ck_curriculum_version_status CHECK (status IN ('draft','published','retired')), 
	CONSTRAINT fk_curriculum_version_curriculum_id_curriculum FOREIGN KEY(curriculum_id) REFERENCES acad.curriculum (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.learner (
	person_id BINARY(16) NOT NULL, 
	learner_number VARCHAR(20) NOT NULL, 
	status VARCHAR(14) NOT NULL, 
	first_enrolled_on DATE, 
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
	CONSTRAINT pk_learner PRIMARY KEY (id), 
	CONSTRAINT uq_learner_tenant_id_person_id UNIQUE (tenant_id, person_id), 
	CONSTRAINT uq_learner_tenant_id_learner_number UNIQUE (tenant_id, learner_number), 
	CONSTRAINT ck_learner_status CHECK (status IN ('enrolled','not_enrolled','completed')), 
	CONSTRAINT fk_learner_person_id_person FOREIGN KEY(person_id) REFERENCES mdm.person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.staff (
	person_id BINARY(16) NOT NULL, 
	staff_number VARCHAR(20) NOT NULL, 
	employer_scope_id BINARY(16) NOT NULL, 
	category VARCHAR(16) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	government_file_number VARCHAR(40), 
	first_appointment_date DATE, 
	confirmation_date DATE, 
	exit_date DATE, 
	exit_reason VARCHAR(20), 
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
	CONSTRAINT pk_staff PRIMARY KEY (id), 
	CONSTRAINT uq_staff_tenant_id_person_id UNIQUE (tenant_id, person_id), 
	CONSTRAINT uq_staff_tenant_id_staff_number UNIQUE (tenant_id, staff_number), 
	CONSTRAINT uq_staff_tenant_id_government_file_number UNIQUE (tenant_id, government_file_number), 
	CONSTRAINT ck_staff_category CHECK (category IN ('teaching','non_teaching')), 
	CONSTRAINT ck_staff_status CHECK (status IN ('active','suspended','on_leave','exited')), 
	CONSTRAINT fk_staff_person_id_person FOREIGN KEY(person_id) REFERENCES mdm.person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_staff_tenant_id_status ON acad.staff (tenant_id, status);

CREATE TABLE acad.admission_application (
	reference VARCHAR(20) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	session_id BINARY(16) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	status VARCHAR(14) NOT NULL, 
	channel VARCHAR(8) NOT NULL, 
	given_name VARCHAR(100) NOT NULL, 
	family_name VARCHAR(100) NOT NULL, 
	other_names VARCHAR(150), 
	date_of_birth DATE NOT NULL, 
	sex VARCHAR(1) NOT NULL, 
	previous_school VARCHAR(200), 
	guardian_name VARCHAR(200) NOT NULL, 
	guardian_phone VARCHAR(20) NOT NULL, 
	guardian_email VARCHAR(254), 
	guardian_relationship VARCHAR(14) NOT NULL, 
	person_id BINARY(16), 
	assessment_score NUMERIC(5, 2), 
	assessment_note VARCHAR(500), 
	decision_note VARCHAR(500), 
	offer_expires_on DATE, 
	due_by DATE NOT NULL, 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	enrolment_id BINARY(16), 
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
	CONSTRAINT pk_admission_application PRIMARY KEY (id), 
	CONSTRAINT uq_admission_application_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT ck_admission_application_status CHECK (status IN ('submitted','under_review','assessment','offered','waitlisted','rejected','accepted','declined','enrolled','withdrawn','expired')), 
	CONSTRAINT ck_admission_application_channel CHECK (channel IN ('school','online','transfer','entrance')), 
	CONSTRAINT ck_admission_application_score CHECK (assessment_score IS NULL OR assessment_score BETWEEN 0 AND 100), 
	CONSTRAINT fk_admission_application_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_admission_application_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id), 
	CONSTRAINT fk_admission_application_person_id_person FOREIGN KEY(person_id) REFERENCES mdm.person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_application_tenant_id_institution_id_status ON acad.admission_application (tenant_id, institution_id, status);

CREATE TABLE acad.admission_criterion (
	institution_id BINARY(16) NOT NULL, 
	code VARCHAR(20) NOT NULL, 
	label VARCHAR(120) NOT NULL, 
	points INTEGER NOT NULL, 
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
	CONSTRAINT pk_admission_criterion PRIMARY KEY (id), 
	CONSTRAINT uq_admission_criterion_institution_id_code UNIQUE (institution_id, code), 
	CONSTRAINT ck_admission_criterion_points CHECK (points BETWEEN 0 AND 100), 
	CONSTRAINT fk_admission_criterion_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.admission_event (
	institution_id BINARY(16) NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	title VARCHAR(150) NOT NULL, 
	starts_at DATETIME(6) NOT NULL, 
	ends_at DATETIME(6) NOT NULL, 
	location VARCHAR(200) NOT NULL, 
	capacity INTEGER NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	notes VARCHAR(1000), 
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
	CONSTRAINT pk_admission_event PRIMARY KEY (id), 
	CONSTRAINT ck_admission_event_kind CHECK (kind IN ('open_day','tour','taster_day','information_evening','meeting')), 
	CONSTRAINT ck_admission_event_status CHECK (status IN ('scheduled','held','cancelled')), 
	CONSTRAINT ck_admission_event_capacity CHECK (capacity BETWEEN 1 AND 5000), 
	CONSTRAINT ck_admission_event_times CHECK (ends_at > starts_at), 
	CONSTRAINT fk_admission_event_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_event_institution_id_starts_at ON acad.admission_event (institution_id, starts_at);

CREATE TABLE acad.admission_intake (
	institution_id BINARY(16) NOT NULL, 
	session_id BINARY(16) NOT NULL, 
	title VARCHAR(150) NOT NULL, 
	year_codes JSON NOT NULL, 
	opens_on DATE NOT NULL, 
	closes_on DATE NOT NULL, 
	fee_minor BIGINT NOT NULL, 
	status VARCHAR(6) NOT NULL, 
	form JSON NOT NULL, 
	welcome VARCHAR(2000), 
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
	CONSTRAINT pk_admission_intake PRIMARY KEY (id), 
	CONSTRAINT ck_admission_intake_status CHECK (status IN ('draft','open','closed')), 
	CONSTRAINT ck_admission_intake_dates CHECK (closes_on >= opens_on), 
	CONSTRAINT ck_admission_intake_fee CHECK (fee_minor >= 0), 
	CONSTRAINT fk_admission_intake_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_admission_intake_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_intake_institution_id_status ON acad.admission_intake (institution_id, status);

CREATE TABLE acad.admission_place (
	institution_id BINARY(16) NOT NULL, 
	session_id BINARY(16) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	places INTEGER NOT NULL, 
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
	CONSTRAINT pk_admission_place PRIMARY KEY (id), 
	CONSTRAINT uq_admission_place_institution_id_session_id_year_code UNIQUE (institution_id, session_id, year_code), 
	CONSTRAINT ck_admission_place_places CHECK (places BETWEEN 0 AND 5000), 
	CONSTRAINT fk_admission_place_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_admission_place_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.admission_source (
	institution_id BINARY(16) NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	cost_minor BIGINT NOT NULL, 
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
	CONSTRAINT pk_admission_source PRIMARY KEY (id), 
	CONSTRAINT uq_admission_source_institution_id_name UNIQUE (institution_id, name), 
	CONSTRAINT ck_admission_source_kind CHECK (kind IN ('advert','referral','website','social','event','agent','press','other')), 
	CONSTRAINT ck_admission_source_cost CHECK (cost_minor >= 0), 
	CONSTRAINT fk_admission_source_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.admission_template (
	institution_id BINARY(16) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	subject VARCHAR(200) NOT NULL, 
	body TEXT NOT NULL, 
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
	CONSTRAINT pk_admission_template PRIMARY KEY (id), 
	CONSTRAINT uq_admission_template_institution_id_name UNIQUE (institution_id, name), 
	CONSTRAINT ck_admission_template_kind CHECK (kind IN ('acknowledgement','prospectus','invitation','interview','offer','waitlist','regret','custom')), 
	CONSTRAINT fk_admission_template_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_template_institution_id_kind_active ON acad.admission_template (institution_id, kind, active);

CREATE TABLE acad.appraisal (
	cycle_id BINARY(16) NOT NULL, 
	staff_id BINARY(16) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	status VARCHAR(14) NOT NULL, 
	appraiser_id BINARY(16), 
	countersigner_id BINARY(16), 
	ratings JSON NOT NULL, 
	score NUMERIC(5, 2), 
	band VARCHAR(16), 
	strengths VARCHAR(1000), 
	improvements VARCHAR(1000), 
	development_plan VARCHAR(1000), 
	recommendation VARCHAR(24) NOT NULL, 
	self_ratings JSON NOT NULL, 
	self_assessed_at DATETIME(6), 
	competency_score NUMERIC(5, 2), 
	objectives_score NUMERIC(5, 2), 
	appraiser_comment VARCHAR(1000), 
	appraisee_comment VARCHAR(1000), 
	countersigner_comment VARCHAR(1000), 
	submitted_at DATETIME(6), 
	countersigned_at DATETIME(6), 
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
	CONSTRAINT pk_appraisal PRIMARY KEY (id), 
	CONSTRAINT uq_appraisal_tenant_id_cycle_id_staff_id_kind UNIQUE (tenant_id, cycle_id, staff_id, kind), 
	CONSTRAINT ck_appraisal_status CHECK (status IN ('draft','submitted','returned','countersigned')), 
	CONSTRAINT ck_appraisal_kind CHECK (kind IN ('annual','probation')), 
	CONSTRAINT ck_appraisal_recommendation CHECK (recommendation IN ('none','promotion','commendation','training','improvement_plan','confirm_appointment','extend_probation','terminate_appointment')), 
	CONSTRAINT fk_appraisal_cycle_id_appraisal_cycle FOREIGN KEY(cycle_id) REFERENCES acad.appraisal_cycle (id), 
	CONSTRAINT fk_appraisal_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_appraisal_tenant_id_staff_id ON acad.appraisal (tenant_id, staff_id);

CREATE TABLE acad.army_ward (
	learner_id BINARY(16) NOT NULL, 
	sponsor_id BINARY(16) NOT NULL, 
	relationship VARCHAR(10) NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	recorded_by BINARY(16), 
	verified_by BINARY(16), 
	verified_at DATETIME(6), 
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
	CONSTRAINT pk_army_ward PRIMARY KEY (id), 
	CONSTRAINT uq_army_ward_tenant_id_learner_id_sponsor_id UNIQUE (tenant_id, learner_id, sponsor_id), 
	CONSTRAINT ck_army_ward_relationship CHECK (relationship IN ('child', 'ward', 'dependant')), 
	CONSTRAINT ck_army_ward_status CHECK (status IN ('pending', 'verified', 'rejected', 'ended')), 
	CONSTRAINT fk_army_ward_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_army_ward_sponsor_id_service_person FOREIGN KEY(sponsor_id) REFERENCES org.service_person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_army_ward_tenant_id_learner_id ON acad.army_ward (tenant_id, learner_id);

CREATE INDEX ix_army_ward_tenant_id_sponsor_id ON acad.army_ward (tenant_id, sponsor_id);

CREATE TABLE acad.award_round (
	qualification_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	session_id BINARY(16) NOT NULL, 
	status VARCHAR(9) NOT NULL, 
	rules JSON NOT NULL, 
	checked_at DATETIME(6), 
	submitted_by BINARY(16), 
	submitted_at DATETIME(6), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	returned_reason VARCHAR(500), 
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
	CONSTRAINT pk_award_round PRIMARY KEY (id), 
	CONSTRAINT uq_award_round_tenant_id_qualification_id_institution_id_b16c UNIQUE (tenant_id, qualification_id, institution_id, session_id), 
	CONSTRAINT ck_award_round_status CHECK (status IN ('draft','submitted','returned','issued')), 
	CONSTRAINT fk_award_round_qualification_id_qualification FOREIGN KEY(qualification_id) REFERENCES acad.qualification (id), 
	CONSTRAINT fk_award_round_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_award_round_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.compliance_rollup (
	run_id BINARY(16) NOT NULL, 
	parent_node_id BINARY(16), 
	level INTEGER NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	institution_id BINARY(16), 
	institutions INTEGER NOT NULL, 
	classes INTEGER NOT NULL, 
	demo_classes INTEGER NOT NULL, 
	score INTEGER, 
	status VARCHAR(9) NOT NULL, 
	due INTEGER NOT NULL, 
	taught_due INTEGER NOT NULL, 
	required INTEGER NOT NULL, 
	offered_required INTEGER NOT NULL, 
	to_assess INTEGER NOT NULL, 
	assessed INTEGER NOT NULL, 
	high INTEGER NOT NULL, 
	medium INTEGER NOT NULL, 
	low INTEGER NOT NULL, 
	off_track INTEGER NOT NULL, 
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
	CONSTRAINT pk_compliance_rollup PRIMARY KEY (id), 
	CONSTRAINT uq_compliance_rollup_tenant_id_run_id_scope_node_id UNIQUE (tenant_id, run_id, scope_node_id), 
	CONSTRAINT fk_compliance_rollup_tenant_id_compliance_run FOREIGN KEY(tenant_id, run_id) REFERENCES acad.compliance_run (tenant_id, id), 
	CONSTRAINT fk_compliance_rollup_tenant_id_institution FOREIGN KEY(tenant_id, institution_id) REFERENCES org.institution (tenant_id, id), 
	CONSTRAINT ck_compliance_rollup_status CHECK (status IN ('on_track','at_risk','off_track'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_compliance_rollup_tenant_id_scope_node_id_created_at ON acad.compliance_rollup (tenant_id, scope_node_id, created_at);

CREATE TABLE acad.curriculum_adoption (
	version_id BINARY(16) NOT NULL, 
	years VARCHAR(255) NOT NULL, 
	from_session VARCHAR(9) NOT NULL, 
	adopted_by BINARY(16), 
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
	CONSTRAINT pk_curriculum_adoption PRIMARY KEY (id), 
	CONSTRAINT uq_curriculum_adoption_tenant_id_scope_node_id_version_i_aff2 UNIQUE (tenant_id, scope_node_id, version_id, from_session), 
	CONSTRAINT fk_curriculum_adoption_version_id_curriculum_version FOREIGN KEY(version_id) REFERENCES acad.curriculum_version (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.curriculum_source_load (
	version_id BINARY(16) NOT NULL, 
	source_id VARCHAR(60) NOT NULL, 
	licence VARCHAR(20) NOT NULL, 
	permission_ref VARCHAR(200), 
	file_name VARCHAR(200) NOT NULL, 
	file_sha256 VARCHAR(64) NOT NULL, 
	topics_added INTEGER NOT NULL, 
	topics_skipped INTEGER NOT NULL, 
	loaded_by BINARY(16), 
	loaded_at DATETIME(6) NOT NULL, 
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
	CONSTRAINT pk_curriculum_source_load PRIMARY KEY (id), 
	CONSTRAINT ck_curriculum_source_load_counts CHECK (topics_added >= 0 AND topics_skipped >= 0), 
	CONSTRAINT fk_curriculum_source_load_version_id_curriculum_version FOREIGN KEY(version_id) REFERENCES acad.curriculum_version (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_curriculum_source_load_tenant_id_version_id ON acad.curriculum_source_load (tenant_id, version_id);

CREATE TABLE acad.learner_guardian (
	learner_id BINARY(16) NOT NULL, 
	guardian_person_id BINARY(16) NOT NULL, 
	relationship VARCHAR(14) NOT NULL, 
	parental_responsibility BOOL NOT NULL, 
	contact_priority INTEGER NOT NULL, 
	lives_with BOOL NOT NULL, 
	court_order_flag BOOL NOT NULL, 
	valid_from DATE NOT NULL, 
	valid_to DATE, 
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
	CONSTRAINT pk_learner_guardian PRIMARY KEY (id), 
	CONSTRAINT uq_learner_guardian_tenant_id_learner_id_guardian_person_id UNIQUE (tenant_id, learner_id, guardian_person_id), 
	CONSTRAINT ck_learner_guardian_relationship CHECK (relationship IN ('mother','father','guardian','grandparent','sibling','aunt_uncle','foster_carer','sponsor','self','other')), 
	CONSTRAINT ck_learner_guardian_priority CHECK (contact_priority BETWEEN 1 AND 9), 
	CONSTRAINT fk_learner_guardian_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_learner_guardian_guardian_person_id_person FOREIGN KEY(guardian_person_id) REFERENCES mdm.person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_learner_guardian_tenant_id_guardian_person_id ON acad.learner_guardian (tenant_id, guardian_person_id);

CREATE TABLE acad.lesson_observation (
	staff_id BINARY(16) NOT NULL, 
	observed_by BINARY(16), 
	observed_on DATE NOT NULL, 
	class_name VARCHAR(60) NOT NULL, 
	subject VARCHAR(80) NOT NULL, 
	topic VARCHAR(200), 
	ratings JSON NOT NULL, 
	score NUMERIC(5, 2) NOT NULL, 
	strengths VARCHAR(1000), 
	improvements VARCHAR(1000), 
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
	CONSTRAINT pk_lesson_observation PRIMARY KEY (id), 
	CONSTRAINT fk_lesson_observation_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_lesson_observation_tenant_id_staff_id ON acad.lesson_observation (tenant_id, staff_id);

CREATE TABLE acad.performance_objective (
	staff_id BINARY(16) NOT NULL, 
	cycle_id BINARY(16) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	measure VARCHAR(300) NOT NULL, 
	target VARCHAR(200) NOT NULL, 
	weight INTEGER NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	agreed_by BINARY(16), 
	mid_year_progress INTEGER, 
	mid_year_note VARCHAR(500), 
	achievement INTEGER, 
	final_note VARCHAR(500), 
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
	CONSTRAINT pk_performance_objective PRIMARY KEY (id), 
	CONSTRAINT ck_performance_objective_weight CHECK (weight BETWEEN 1 AND 100), 
	CONSTRAINT ck_performance_objective_mid_year CHECK (mid_year_progress IS NULL OR mid_year_progress BETWEEN 0 AND 100), 
	CONSTRAINT ck_performance_objective_achievement CHECK (achievement IS NULL OR achievement BETWEEN 0 AND 100), 
	CONSTRAINT ck_performance_objective_status CHECK (status IN ('agreed','reviewed','assessed','dropped')), 
	CONSTRAINT fk_performance_objective_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id), 
	CONSTRAINT fk_performance_objective_cycle_id_appraisal_cycle FOREIGN KEY(cycle_id) REFERENCES acad.appraisal_cycle (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_performance_objective_tenant_id_staff_id_cycle_id ON acad.performance_objective (tenant_id, staff_id, cycle_id);

CREATE TABLE acad.posting_request (
	staff_id BINARY(16) NOT NULL, 
	to_scope_id BINARY(16) NOT NULL, 
	to_institution_id BINARY(16), 
	position VARCHAR(100) NOT NULL, 
	grade_level INTEGER, 
	step INTEGER, 
	salary_structure VARCHAR(16), 
	appointment_type VARCHAR(20) NOT NULL, 
	effective_date DATE NOT NULL, 
	reason VARCHAR(255), 
	reference VARCHAR(60), 
	status VARCHAR(12) NOT NULL, 
	requested_by BINARY(16), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(255), 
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
	CONSTRAINT pk_posting_request PRIMARY KEY (id), 
	CONSTRAINT ck_posting_request_status CHECK (status IN ('pending','approved','rejected','cancelled')), 
	CONSTRAINT fk_posting_request_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id), 
	CONSTRAINT fk_posting_request_to_institution_id_institution FOREIGN KEY(to_institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_posting_request_tenant_id_staff_id ON acad.posting_request (tenant_id, staff_id);

CREATE INDEX ix_posting_request_tenant_id_status ON acad.posting_request (tenant_id, status);

CREATE TABLE acad.report_comment (
	learner_id BINARY(16) NOT NULL, 
	term_id BINARY(16) NOT NULL, 
	class_teacher VARCHAR(500), 
	head VARCHAR(500), 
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
	CONSTRAINT pk_report_comment PRIMARY KEY (id), 
	CONSTRAINT uq_report_comment_tenant_id_learner_id_term_id UNIQUE (tenant_id, learner_id, term_id), 
	CONSTRAINT fk_report_comment_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_report_comment_term_id_academic_period FOREIGN KEY(term_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.room (
	institution_id BINARY(16) NOT NULL, 
	code VARCHAR(20) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	capacity INTEGER NOT NULL, 
	building VARCHAR(100), 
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
	CONSTRAINT pk_room PRIMARY KEY (id), 
	CONSTRAINT uq_room_tenant_id_institution_id_code UNIQUE (tenant_id, institution_id, code), 
	CONSTRAINT ck_room_kind CHECK (kind IN ('classroom','laboratory','workshop','ict','library','hall','lecture_theatre','other')), 
	CONSTRAINT ck_room_capacity CHECK (capacity BETWEEN 1 AND 2000), 
	CONSTRAINT fk_room_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.staff_post (
	staff_id BINARY(16) NOT NULL, 
	post_scope_id BINARY(16) NOT NULL, 
	institution_id BINARY(16), 
	position VARCHAR(100) NOT NULL, 
	grade_level INTEGER, 
	step INTEGER, 
	salary_structure VARCHAR(16), 
	is_primary BOOL NOT NULL, 
	fte NUMERIC(3, 2) NOT NULL, 
	appointment_type VARCHAR(20) NOT NULL, 
	start_date DATE NOT NULL, 
	end_date DATE, 
	reference VARCHAR(60), 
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
	CONSTRAINT pk_staff_post PRIMARY KEY (id), 
	CONSTRAINT ck_staff_post_grade CHECK (grade_level IS NULL OR grade_level BETWEEN 1 AND 17), 
	CONSTRAINT ck_staff_post_step CHECK (step IS NULL OR step BETWEEN 1 AND 15), 
	CONSTRAINT ck_staff_post_fte CHECK (fte > 0 AND fte <= 1), 
	CONSTRAINT ck_staff_post_appointment_type CHECK (appointment_type IN ('first_appointment','posting','transfer','promotion','acting','secondment','redeployment','contract')), 
	CONSTRAINT ck_staff_post_dates CHECK (end_date IS NULL OR end_date >= start_date), 
	CONSTRAINT fk_staff_post_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id), 
	CONSTRAINT fk_staff_post_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_staff_post_tenant_id_institution_id ON acad.staff_post (tenant_id, institution_id);

CREATE INDEX ix_staff_post_tenant_id_staff_id ON acad.staff_post (tenant_id, staff_id);

CREATE TABLE acad.staff_qualification (
	staff_id BINARY(16) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	title VARCHAR(150) NOT NULL, 
	awarding_body VARCHAR(200), 
	year INTEGER, 
	teaching BOOL NOT NULL, 
	verified_at DATETIME(6), 
	verified_by BINARY(16), 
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
	CONSTRAINT pk_staff_qualification PRIMARY KEY (id), 
	CONSTRAINT ck_staff_qualification_kind CHECK (kind IN ('phd','masters','pgde','degree','hnd','nce','nd','diploma','certificate','other')), 
	CONSTRAINT fk_staff_qualification_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_staff_qualification_tenant_id_staff_id ON acad.staff_qualification (tenant_id, staff_id);

CREATE TABLE acad.subject (
	code VARCHAR(16) NOT NULL, 
	name VARCHAR(150) NOT NULL, 
	group_name VARCHAR(60), 
	institution_id BINARY(16), 
	institution_key VARCHAR(36) NOT NULL, 
	units INTEGER, 
	year_code VARCHAR(8), 
	semester INTEGER, 
	department VARCHAR(100), 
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
	CONSTRAINT pk_subject PRIMARY KEY (id), 
	CONSTRAINT uq_subject_tenant_id_institution_key_code UNIQUE (tenant_id, institution_key, code), 
	CONSTRAINT uq_subject_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT ck_subject_units CHECK (units IS NULL OR units BETWEEN 0 AND 30), 
	CONSTRAINT ck_subject_semester CHECK (semester IS NULL OR semester IN (1, 2)), 
	CONSTRAINT fk_subject_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.teacher_registration (
	staff_id BINARY(16) NOT NULL, 
	body_code VARCHAR(24) NOT NULL, 
	number VARCHAR(40) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	registered_on DATE, 
	expires_on DATE, 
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
	CONSTRAINT pk_teacher_registration PRIMARY KEY (id), 
	CONSTRAINT uq_teacher_registration_tenant_id_body_code_number UNIQUE (tenant_id, body_code, number), 
	CONSTRAINT ck_teacher_registration_status CHECK (status IN ('registered','provisional','expired','suspended')), 
	CONSTRAINT fk_teacher_registration_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_teacher_registration_tenant_id_staff_id ON acad.teacher_registration (tenant_id, staff_id);

CREATE TABLE acad.term_review (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	term_id BINARY(16) NOT NULL, 
	statement VARCHAR(1000) NOT NULL, 
	findings INTEGER NOT NULL, 
	snapshot TEXT NOT NULL, 
	by_user BINARY(16), 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_term_review PRIMARY KEY (id), 
	CONSTRAINT fk_term_review_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_term_review_term_id_academic_period FOREIGN KEY(term_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_term_review_tenant_id_institution_id_term_id ON acad.term_review (tenant_id, institution_id, term_id);

CREATE TABLE acad.transcript_issue (
	learner_id BINARY(16) NOT NULL, 
	reference VARCHAR(24) NOT NULL, 
	purpose VARCHAR(200) NOT NULL, 
	content JSON NOT NULL, 
	content_sha256 VARCHAR(64) NOT NULL, 
	issued_by BINARY(16), 
	issued_on DATE NOT NULL, 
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
	CONSTRAINT pk_transcript_issue PRIMARY KEY (id), 
	CONSTRAINT uq_transcript_issue_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT fk_transcript_issue_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_transcript_issue_tenant_id_learner_id ON acad.transcript_issue (tenant_id, learner_id);

CREATE TABLE acad.admission_application_criterion (
	application_id BINARY(16) NOT NULL, 
	criterion_id BINARY(16) NOT NULL, 
	evidence VARCHAR(255) NOT NULL, 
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
	CONSTRAINT pk_admission_application_criterion PRIMARY KEY (id), 
	CONSTRAINT uq_admission_application_criterion_application_id_criterion_id UNIQUE (application_id, criterion_id), 
	CONSTRAINT fk_admission_application_criterion_application_id_admiss_0f2e FOREIGN KEY(application_id) REFERENCES acad.admission_application (id), 
	CONSTRAINT fk_admission_application_criterion_criterion_id_admissio_43e4 FOREIGN KEY(criterion_id) REFERENCES acad.admission_criterion (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.admission_enquiry (
	reference VARCHAR(20) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	session_id BINARY(16), 
	year_code VARCHAR(8) NOT NULL, 
	channel VARCHAR(8) NOT NULL, 
	source_id BINARY(16), 
	status VARCHAR(12) NOT NULL, 
	child_given_name VARCHAR(100) NOT NULL, 
	child_family_name VARCHAR(100) NOT NULL, 
	child_date_of_birth DATE, 
	child_sex VARCHAR(1), 
	guardian_name VARCHAR(200) NOT NULL, 
	guardian_phone VARCHAR(20) NOT NULL, 
	guardian_email VARCHAR(254), 
	notes VARCHAR(1000), 
	follow_up_on DATE, 
	assigned_to BINARY(16), 
	prospectus_requested BOOL NOT NULL, 
	prospectus_sent_on DATE, 
	prospectus_method VARCHAR(9), 
	application_id BINARY(16), 
	closed_reason VARCHAR(255), 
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
	CONSTRAINT pk_admission_enquiry PRIMARY KEY (id), 
	CONSTRAINT uq_admission_enquiry_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT ck_admission_enquiry_channel CHECK (channel IN ('phone','walk_in','email','website','event','referral','other')), 
	CONSTRAINT ck_admission_enquiry_status CHECK (status IN ('new','contacted','visit_booked','visited','applied','closed')), 
	CONSTRAINT ck_admission_enquiry_prospectus CHECK (prospectus_method IS NULL OR prospectus_method IN ('email','post','in_person')), 
	CONSTRAINT fk_admission_enquiry_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_admission_enquiry_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id), 
	CONSTRAINT fk_admission_enquiry_source_id_admission_source FOREIGN KEY(source_id) REFERENCES acad.admission_source (id), 
	CONSTRAINT fk_admission_enquiry_application_id_admission_application FOREIGN KEY(application_id) REFERENCES acad.admission_application (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_enquiry_institution_id_created_at ON acad.admission_enquiry (institution_id, created_at);

CREATE INDEX ix_admission_enquiry_tenant_id_institution_id_status ON acad.admission_enquiry (tenant_id, institution_id, status);

CREATE TABLE acad.admission_interview (
	institution_id BINARY(16) NOT NULL, 
	application_id BINARY(16) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	scheduled_at DATETIME(6) NOT NULL, 
	location VARCHAR(200) NOT NULL, 
	interviewer_user_id BINARY(16), 
	status VARCHAR(10) NOT NULL, 
	score NUMERIC(5, 2), 
	outcome VARCHAR(500), 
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
	CONSTRAINT pk_admission_interview PRIMARY KEY (id), 
	CONSTRAINT ck_admission_interview_kind CHECK (kind IN ('interview','assessment')), 
	CONSTRAINT ck_admission_interview_status CHECK (status IN ('scheduled','completed','no_show','cancelled')), 
	CONSTRAINT ck_admission_interview_score CHECK (score IS NULL OR score BETWEEN 0 AND 100), 
	CONSTRAINT fk_admission_interview_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_admission_interview_application_id_admission_application FOREIGN KEY(application_id) REFERENCES acad.admission_application (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_interview_application_id ON acad.admission_interview (application_id);

CREATE INDEX ix_admission_interview_institution_id_scheduled_at ON acad.admission_interview (institution_id, scheduled_at);

CREATE TABLE acad.appraisal_appeal (
	appraisal_id BINARY(16) NOT NULL, 
	grounds VARCHAR(2000) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	lodged_by BINARY(16), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(1000), 
	revised_ratings JSON, 
	revised_score NUMERIC(5, 2), 
	revised_band VARCHAR(16), 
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
	CONSTRAINT pk_appraisal_appeal PRIMARY KEY (id), 
	CONSTRAINT uq_appraisal_appeal_tenant_id_appraisal_id UNIQUE (tenant_id, appraisal_id), 
	CONSTRAINT ck_appraisal_appeal_status CHECK (status IN ('lodged','upheld','dismissed')), 
	CONSTRAINT fk_appraisal_appeal_appraisal_id_appraisal FOREIGN KEY(appraisal_id) REFERENCES acad.appraisal (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.award_candidate (
	round_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	eligible BOOL, 
	checks JSON NOT NULL, 
	decision VARCHAR(8) NOT NULL, 
	reason VARCHAR(500), 
	certificate_id BINARY(16), 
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
	CONSTRAINT pk_award_candidate PRIMARY KEY (id), 
	CONSTRAINT uq_award_candidate_round_id_learner_id UNIQUE (round_id, learner_id), 
	CONSTRAINT ck_award_candidate_decision CHECK (decision IN ('award','withhold')), 
	CONSTRAINT fk_award_candidate_round_id_award_round FOREIGN KEY(round_id) REFERENCES acad.award_round (id), 
	CONSTRAINT fk_award_candidate_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.certificate (
	certificate_no VARCHAR(24) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	qualification_id BINARY(16) NOT NULL, 
	round_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	issued_on DATE NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	content JSON NOT NULL, 
	content_hash VARCHAR(64) NOT NULL, 
	vc_json JSON NOT NULL, 
	signature VARCHAR(120) NOT NULL, 
	code_hash BINARY(32) NOT NULL, 
	supersedes_id BINARY(16), 
	superseded_by BINARY(16), 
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
	CONSTRAINT pk_certificate PRIMARY KEY (id), 
	CONSTRAINT uq_certificate_tenant_id_certificate_no UNIQUE (tenant_id, certificate_no), 
	CONSTRAINT ck_certificate_status CHECK (status IN ('valid','revoked','superseded')), 
	CONSTRAINT fk_certificate_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_certificate_qualification_id_qualification FOREIGN KEY(qualification_id) REFERENCES acad.qualification (id), 
	CONSTRAINT fk_certificate_round_id_award_round FOREIGN KEY(round_id) REFERENCES acad.award_round (id), 
	CONSTRAINT fk_certificate_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_certificate_supersedes_id_certificate FOREIGN KEY(supersedes_id) REFERENCES acad.certificate (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_certificate_tenant_id_learner_id ON acad.certificate (tenant_id, learner_id);

CREATE TABLE acad.class_group (
	institution_id BINARY(16) NOT NULL, 
	session_id BINARY(16) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	arm VARCHAR(20) NOT NULL, 
	name VARCHAR(60) NOT NULL, 
	capacity INTEGER NOT NULL, 
	room_id BINARY(16), 
	class_teacher_staff_id BINARY(16), 
	assistant_staff_id BINARY(16), 
	curriculum_version_id BINARY(16), 
	status VARCHAR(8) NOT NULL, 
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
	CONSTRAINT pk_class_group PRIMARY KEY (id), 
	CONSTRAINT uq_class_group_tenant_id_institution_id_session_id_year_code_arm UNIQUE (tenant_id, institution_id, session_id, year_code, arm), 
	CONSTRAINT uq_class_group_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT ck_class_group_capacity CHECK (capacity BETWEEN 1 AND 120), 
	CONSTRAINT ck_class_group_status CHECK (status IN ('active','closed')), 
	CONSTRAINT fk_class_group_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_class_group_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id), 
	CONSTRAINT fk_class_group_room_id_room FOREIGN KEY(room_id) REFERENCES acad.room (id), 
	CONSTRAINT fk_class_group_class_teacher_staff_id_staff FOREIGN KEY(class_teacher_staff_id) REFERENCES acad.staff (id), 
	CONSTRAINT fk_class_group_assistant_staff_id_staff FOREIGN KEY(assistant_staff_id) REFERENCES acad.staff (id), 
	CONSTRAINT fk_class_group_curriculum_version_id_curriculum_version FOREIGN KEY(curriculum_version_id) REFERENCES acad.curriculum_version (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_class_group_tenant_id_class_teacher_staff_id ON acad.class_group (tenant_id, class_teacher_staff_id);

CREATE TABLE acad.cpd_participation (
	staff_id BINARY(16) NOT NULL, 
	programme_id BINARY(16), 
	title VARCHAR(200) NOT NULL, 
	provider VARCHAR(200), 
	category VARCHAR(24) NOT NULL, 
	activity_type VARCHAR(18) NOT NULL, 
	started_on DATE, 
	completed_on DATE, 
	hours NUMERIC(6, 1), 
	credit_points INTEGER NOT NULL, 
	status VARCHAR(14) NOT NULL, 
	source VARCHAR(12) NOT NULL, 
	appraisal_id BINARY(16), 
	evidence VARCHAR(300), 
	reflection VARCHAR(1000), 
	nominated_by BINARY(16), 
	verified_by BINARY(16), 
	verified_at DATETIME(6), 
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
	CONSTRAINT pk_cpd_participation PRIMARY KEY (id), 
	CONSTRAINT ck_cpd_participation_status CHECK (status IN ('nominated','enrolled','attended','completed','verified','rejected','withdrawn','self_reported')), 
	CONSTRAINT ck_cpd_participation_activity_type CHECK (activity_type IN ('programme','workshop','course','conference','mentoring','peer_observation','research','qualification','other')), 
	CONSTRAINT ck_cpd_participation_category CHECK (category IN ('subject_knowledge','pedagogy','ict','leadership','assessment','inclusive_education','safeguarding','early_years','literacy_numeracy','wellbeing','other')), 
	CONSTRAINT fk_cpd_participation_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id), 
	CONSTRAINT fk_cpd_participation_programme_id_cpd_programme FOREIGN KEY(programme_id) REFERENCES acad.cpd_programme (id), 
	CONSTRAINT fk_cpd_participation_appraisal_id_appraisal FOREIGN KEY(appraisal_id) REFERENCES acad.appraisal (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_cpd_participation_tenant_id_programme_id ON acad.cpd_participation (tenant_id, programme_id);

CREATE INDEX ix_cpd_participation_tenant_id_staff_id ON acad.cpd_participation (tenant_id, staff_id);

CREATE TABLE acad.curriculum_entry (
	version_id BINARY(16) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	subject_id BINARY(16) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	periods_per_week INTEGER, 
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
	CONSTRAINT pk_curriculum_entry PRIMARY KEY (id), 
	CONSTRAINT uq_curriculum_entry_tenant_id_version_id_year_code_subject_id UNIQUE (tenant_id, version_id, year_code, subject_id), 
	CONSTRAINT ck_curriculum_entry_kind CHECK (kind IN ('core','elective','optional')), 
	CONSTRAINT ck_curriculum_entry_periods CHECK (periods_per_week IS NULL OR periods_per_week BETWEEN 0 AND 20), 
	CONSTRAINT fk_curriculum_entry_version_id_curriculum_version FOREIGN KEY(version_id) REFERENCES acad.curriculum_version (id), 
	CONSTRAINT fk_curriculum_entry_subject_id_subject FOREIGN KEY(subject_id) REFERENCES acad.subject (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.enrolment (
	learner_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	session_id BINARY(16) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	mode VARCHAR(10) NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	admission_number VARCHAR(30), 
	valid_from DATE NOT NULL, 
	valid_to DATE, 
	exit_reason VARCHAR(255), 
	application_id BINARY(16), 
	previous_id BINARY(16), 
	age_override VARCHAR(255), 
	active_key VARCHAR(36), 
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
	CONSTRAINT pk_enrolment PRIMARY KEY (id), 
	CONSTRAINT uq_enrolment_tenant_id_active_key UNIQUE (tenant_id, active_key), 
	CONSTRAINT ck_enrolment_status CHECK (status IN ('active','completed','transferred_out','withdrawn','graduated')), 
	CONSTRAINT ck_enrolment_mode CHECK (mode IN ('full_time','part_time','distance')), 
	CONSTRAINT ck_enrolment_source CHECK (source IN ('admission','direct','import','transfer','promotion')), 
	CONSTRAINT ck_enrolment_dates CHECK (valid_to IS NULL OR valid_to >= valid_from), 
	CONSTRAINT fk_enrolment_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_enrolment_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_enrolment_session_id_academic_period FOREIGN KEY(session_id) REFERENCES acad.academic_period (id), 
	CONSTRAINT fk_enrolment_application_id_admission_application FOREIGN KEY(application_id) REFERENCES acad.admission_application (id), 
	CONSTRAINT fk_enrolment_previous_id_enrolment FOREIGN KEY(previous_id) REFERENCES acad.enrolment (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_enrolment_tenant_id_institution_id_session_id_status ON acad.enrolment (tenant_id, institution_id, session_id, status);

CREATE INDEX ix_enrolment_tenant_id_learner_id ON acad.enrolment (tenant_id, learner_id);

CREATE TABLE acad.exam_series (
	institution_id BINARY(16) NOT NULL, 
	body_id BINARY(16) NOT NULL, 
	exam_code VARCHAR(24) NOT NULL, 
	year INTEGER NOT NULL, 
	sitting VARCHAR(40) NOT NULL, 
	entry VARCHAR(10) NOT NULL, 
	link_id BINARY(16), 
	centre_number VARCHAR(40), 
	entries_close DATE, 
	status VARCHAR(8) NOT NULL, 
	closed_at DATETIME(6), 
	closed_by BINARY(16), 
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
	CONSTRAINT pk_exam_series PRIMARY KEY (id), 
	CONSTRAINT uq_exam_series_tenant_id_institution_id_body_id_exam_cod_33cd UNIQUE (tenant_id, institution_id, body_id, exam_code, year, sitting), 
	CONSTRAINT ck_exam_series_year CHECK (year BETWEEN 2000 AND 2100), 
	CONSTRAINT ck_exam_series_entry CHECK (entry IN ('centre','individual')), 
	CONSTRAINT ck_exam_series_status CHECK (status IN ('open','closed','results')), 
	CONSTRAINT fk_exam_series_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_exam_series_body_id_education_body FOREIGN KEY(body_id) REFERENCES org.education_body (id), 
	CONSTRAINT fk_exam_series_link_id_institution_body_link FOREIGN KEY(link_id) REFERENCES org.institution_body_link (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_exam_series_tenant_id_institution_id_year ON acad.exam_series (tenant_id, institution_id, year);

CREATE TABLE acad.intake_slot (
	intake_id BINARY(16) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	starts_at DATETIME(6) NOT NULL, 
	location VARCHAR(200) NOT NULL, 
	capacity INTEGER NOT NULL, 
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
	CONSTRAINT pk_intake_slot PRIMARY KEY (id), 
	CONSTRAINT ck_intake_slot_kind CHECK (kind IN ('interview','assessment')), 
	CONSTRAINT ck_intake_slot_capacity CHECK (capacity BETWEEN 1 AND 500), 
	CONSTRAINT fk_intake_slot_intake_id_admission_intake FOREIGN KEY(intake_id) REFERENCES acad.admission_intake (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_intake_slot_intake_id_starts_at ON acad.intake_slot (intake_id, starts_at);

CREATE TABLE acad.online_application (
	account_id BINARY(16) NOT NULL, 
	intake_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	draft JSON NOT NULL, 
	consent_at DATETIME(6), 
	fee_minor BIGINT NOT NULL, 
	payment_ref VARCHAR(40), 
	fee_paid_at DATETIME(6), 
	application_id BINARY(16), 
	submitted_at DATETIME(6), 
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
	CONSTRAINT pk_online_application PRIMARY KEY (id), 
	CONSTRAINT ck_online_application_status CHECK (status IN ('draft','submitted','withdrawn')), 
	CONSTRAINT fk_online_application_account_id_applicant_account FOREIGN KEY(account_id) REFERENCES acad.applicant_account (id), 
	CONSTRAINT fk_online_application_intake_id_admission_intake FOREIGN KEY(intake_id) REFERENCES acad.admission_intake (id), 
	CONSTRAINT fk_online_application_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_online_application_application_id_admission_application FOREIGN KEY(application_id) REFERENCES acad.admission_application (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_online_application_account_id ON acad.online_application (account_id);

CREATE INDEX ix_online_application_intake_id_status ON acad.online_application (intake_id, status);

CREATE TABLE acad.admission_letter (
	institution_id BINARY(16) NOT NULL, 
	template_id BINARY(16) NOT NULL, 
	enquiry_id BINARY(16), 
	application_id BINARY(16), 
	channel VARCHAR(5) NOT NULL, 
	to_address VARCHAR(254), 
	subject VARCHAR(200) NOT NULL, 
	body TEXT NOT NULL, 
	sent_at DATETIME(6) NOT NULL, 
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
	CONSTRAINT pk_admission_letter PRIMARY KEY (id), 
	CONSTRAINT ck_admission_letter_channel CHECK (channel IN ('email','print')), 
	CONSTRAINT ck_admission_letter_about CHECK (enquiry_id IS NOT NULL OR application_id IS NOT NULL), 
	CONSTRAINT fk_admission_letter_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_admission_letter_template_id_admission_template FOREIGN KEY(template_id) REFERENCES acad.admission_template (id), 
	CONSTRAINT fk_admission_letter_enquiry_id_admission_enquiry FOREIGN KEY(enquiry_id) REFERENCES acad.admission_enquiry (id), 
	CONSTRAINT fk_admission_letter_application_id_admission_application FOREIGN KEY(application_id) REFERENCES acad.admission_application (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_letter_application_id ON acad.admission_letter (application_id);

CREATE INDEX ix_admission_letter_enquiry_id ON acad.admission_letter (enquiry_id);

CREATE TABLE acad.admission_visit (
	institution_id BINARY(16) NOT NULL, 
	enquiry_id BINARY(16) NOT NULL, 
	event_id BINARY(16), 
	kind VARCHAR(6) NOT NULL, 
	scheduled_at DATETIME(6) NOT NULL, 
	party_size INTEGER NOT NULL, 
	host_user_id BINARY(16), 
	status VARCHAR(10) NOT NULL, 
	outcome VARCHAR(500), 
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
	CONSTRAINT pk_admission_visit PRIMARY KEY (id), 
	CONSTRAINT ck_admission_visit_kind CHECK (kind IN ('event','tour','meeting')), 
	CONSTRAINT ck_admission_visit_status CHECK (status IN ('booked','attended','no_show','cancelled')), 
	CONSTRAINT ck_admission_visit_party CHECK (party_size BETWEEN 1 AND 10), 
	CONSTRAINT ck_admission_visit_event CHECK ((kind = 'event') = (event_id IS NOT NULL)), 
	CONSTRAINT fk_admission_visit_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_admission_visit_enquiry_id_admission_enquiry FOREIGN KEY(enquiry_id) REFERENCES acad.admission_enquiry (id), 
	CONSTRAINT fk_admission_visit_event_id_admission_event FOREIGN KEY(event_id) REFERENCES acad.admission_event (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_admission_visit_enquiry_id ON acad.admission_visit (enquiry_id);

CREATE INDEX ix_admission_visit_event_id_status ON acad.admission_visit (event_id, status);

CREATE INDEX ix_admission_visit_institution_id_scheduled_at ON acad.admission_visit (institution_id, scheduled_at);

CREATE TABLE acad.applicant_document (
	online_application_id BINARY(16) NOT NULL, 
	kind VARCHAR(18) NOT NULL, 
	filename VARCHAR(120) NOT NULL, 
	mime VARCHAR(40) NOT NULL, 
	size INTEGER NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	blob_key VARCHAR(200) NOT NULL, 
	scan_status VARCHAR(8) NOT NULL, 
	deleted_at DATETIME(6), 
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
	CONSTRAINT pk_applicant_document PRIMARY KEY (id), 
	CONSTRAINT ck_applicant_document_kind CHECK (kind IN ('birth_certificate','report','other')), 
	CONSTRAINT ck_applicant_document_scan_status CHECK (scan_status IN ('clean','pending','infected')), 
	CONSTRAINT fk_applicant_document_online_application_id_online_application FOREIGN KEY(online_application_id) REFERENCES acad.online_application (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_applicant_document_online_application_id ON acad.applicant_document (online_application_id);

CREATE TABLE acad.certificate_event (
	certificate_id BINARY(16) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	at DATETIME(6) NOT NULL, 
	`by` BINARY(16), 
	reason VARCHAR(500), 
	request_id BINARY(16), 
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
	CONSTRAINT pk_certificate_event PRIMARY KEY (id), 
	CONSTRAINT ck_certificate_event_kind CHECK (kind IN ('issued','revoked','superseded')), 
	CONSTRAINT fk_certificate_event_certificate_id_certificate FOREIGN KEY(certificate_id) REFERENCES acad.certificate (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_certificate_event_tenant_id_certificate_id ON acad.certificate_event (tenant_id, certificate_id);

CREATE TABLE acad.certificate_request (
	certificate_id BINARY(16) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	evidence TEXT NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	requested_by BINARY(16), 
	requested_at DATETIME(6) NOT NULL, 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(500), 
	new_certificate_id BINARY(16), 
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
	CONSTRAINT pk_certificate_request PRIMARY KEY (id), 
	CONSTRAINT ck_certificate_request_kind CHECK (kind IN ('reissue','revoke')), 
	CONSTRAINT ck_certificate_request_status CHECK (status IN ('pending','approved','rejected')), 
	CONSTRAINT fk_certificate_request_certificate_id_certificate FOREIGN KEY(certificate_id) REFERENCES acad.certificate (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_certificate_request_tenant_id_status ON acad.certificate_request (tenant_id, status);

CREATE TABLE acad.class_membership (
	enrolment_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	class_group_id BINARY(16) NOT NULL, 
	valid_from DATE NOT NULL, 
	valid_to DATE, 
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
	CONSTRAINT pk_class_membership PRIMARY KEY (id), 
	CONSTRAINT ck_class_membership_dates CHECK (valid_to IS NULL OR valid_to >= valid_from), 
	CONSTRAINT fk_class_membership_enrolment_id_enrolment FOREIGN KEY(enrolment_id) REFERENCES acad.enrolment (id), 
	CONSTRAINT fk_class_membership_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_class_membership_class_group_id_class_group FOREIGN KEY(class_group_id) REFERENCES acad.class_group (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_class_membership_tenant_id_class_group_id ON acad.class_membership (tenant_id, class_group_id);

CREATE INDEX ix_class_membership_tenant_id_enrolment_id ON acad.class_membership (tenant_id, enrolment_id);

CREATE TABLE acad.compliance_class (
	run_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	class_group_id BINARY(16) NOT NULL, 
	term_id BINARY(16) NOT NULL, 
	class_name VARCHAR(60) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	score INTEGER, 
	status VARCHAR(9) NOT NULL, 
	week_now INTEGER, 
	weeks INTEGER NOT NULL, 
	required INTEGER NOT NULL, 
	offered_required INTEGER NOT NULL, 
	due INTEGER NOT NULL, 
	taught_due INTEGER NOT NULL, 
	to_assess INTEGER NOT NULL, 
	assessed INTEGER NOT NULL, 
	lessons INTEGER NOT NULL, 
	lessons_due INTEGER NOT NULL, 
	high INTEGER NOT NULL, 
	medium INTEGER NOT NULL, 
	low INTEGER NOT NULL, 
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
	CONSTRAINT pk_compliance_class PRIMARY KEY (id), 
	CONSTRAINT uq_compliance_class_tenant_id_id UNIQUE (tenant_id, id), 
	CONSTRAINT uq_compliance_class_tenant_id_run_id_class_group_id UNIQUE (tenant_id, run_id, class_group_id), 
	CONSTRAINT fk_compliance_class_tenant_id_compliance_run FOREIGN KEY(tenant_id, run_id) REFERENCES acad.compliance_run (tenant_id, id), 
	CONSTRAINT fk_compliance_class_tenant_id_institution FOREIGN KEY(tenant_id, institution_id) REFERENCES org.institution (tenant_id, id), 
	CONSTRAINT fk_compliance_class_tenant_id_class_group FOREIGN KEY(tenant_id, class_group_id) REFERENCES acad.class_group (tenant_id, id), 
	CONSTRAINT fk_compliance_class_tenant_id_academic_period FOREIGN KEY(tenant_id, term_id) REFERENCES acad.academic_period (tenant_id, id), 
	CONSTRAINT ck_compliance_class_status CHECK (status IN ('on_track','at_risk','off_track')), 
	CONSTRAINT ck_compliance_class_score CHECK (score IS NULL OR score BETWEEN 0 AND 100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_compliance_class_tenant_id_class_group_id ON acad.compliance_class (tenant_id, class_group_id);

CREATE INDEX ix_compliance_class_tenant_id_institution_id ON acad.compliance_class (tenant_id, institution_id);

CREATE TABLE acad.development_action (
	staff_id BINARY(16) NOT NULL, 
	appraisal_id BINARY(16), 
	need VARCHAR(300) NOT NULL, 
	action VARCHAR(300) NOT NULL, 
	category VARCHAR(24) NOT NULL, 
	due_date DATE, 
	status VARCHAR(12) NOT NULL, 
	participation_id BINARY(16), 
	outcome VARCHAR(500), 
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
	CONSTRAINT pk_development_action PRIMARY KEY (id), 
	CONSTRAINT ck_development_action_status CHECK (status IN ('planned','in_progress','done','dropped')), 
	CONSTRAINT ck_development_action_category CHECK (category IN ('subject_knowledge','pedagogy','ict','leadership','assessment','inclusive_education','safeguarding','early_years','literacy_numeracy','wellbeing','other')), 
	CONSTRAINT fk_development_action_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id), 
	CONSTRAINT fk_development_action_appraisal_id_appraisal FOREIGN KEY(appraisal_id) REFERENCES acad.appraisal (id), 
	CONSTRAINT fk_development_action_participation_id_cpd_participation FOREIGN KEY(participation_id) REFERENCES acad.cpd_participation (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_development_action_tenant_id_staff_id ON acad.development_action (tenant_id, staff_id);

CREATE TABLE acad.exam_entry (
	series_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	candidate_number VARCHAR(40) NOT NULL, 
	serial INTEGER, 
	status VARCHAR(10) NOT NULL, 
	result_status VARCHAR(10) NOT NULL, 
	results_at DATETIME(6), 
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
	CONSTRAINT pk_exam_entry PRIMARY KEY (id), 
	CONSTRAINT uq_exam_entry_tenant_id_series_id_learner_id UNIQUE (tenant_id, series_id, learner_id), 
	CONSTRAINT uq_exam_entry_series_id_candidate_number UNIQUE (series_id, candidate_number), 
	CONSTRAINT ck_exam_entry_status CHECK (status IN ('entered','withdrawn')), 
	CONSTRAINT ck_exam_entry_result_status CHECK (result_status IN ('pending','released','withheld','cancelled')), 
	CONSTRAINT fk_exam_entry_series_id_exam_series FOREIGN KEY(series_id) REFERENCES acad.exam_series (id), 
	CONSTRAINT fk_exam_entry_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_exam_entry_tenant_id_learner_id ON acad.exam_entry (tenant_id, learner_id);

CREATE TABLE acad.exam_result_import (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	series_id BINARY(16) NOT NULL, 
	source VARCHAR(40) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	`rows` INTEGER NOT NULL, 
	released INTEGER NOT NULL, 
	withheld INTEGER NOT NULL, 
	changed INTEGER NOT NULL, 
	by_user BINARY(16), 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_exam_result_import PRIMARY KEY (id), 
	CONSTRAINT fk_exam_result_import_series_id_exam_series FOREIGN KEY(series_id) REFERENCES acad.exam_series (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_exam_result_import_tenant_id_series_id ON acad.exam_result_import (tenant_id, series_id);

CREATE TABLE acad.learner_transfer (
	learner_id BINARY(16) NOT NULL, 
	from_enrolment_id BINARY(16) NOT NULL, 
	from_institution_id BINARY(16) NOT NULL, 
	to_institution_id BINARY(16) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	effective_on DATE NOT NULL, 
	reason VARCHAR(255) NOT NULL, 
	handover_note VARCHAR(2000), 
	status VARCHAR(10) NOT NULL, 
	requested_by BINARY(16), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(255), 
	new_enrolment_id BINARY(16), 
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
	CONSTRAINT pk_learner_transfer PRIMARY KEY (id), 
	CONSTRAINT ck_learner_transfer_status CHECK (status IN ('requested','accepted','declined','cancelled')), 
	CONSTRAINT fk_learner_transfer_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_learner_transfer_from_enrolment_id_enrolment FOREIGN KEY(from_enrolment_id) REFERENCES acad.enrolment (id), 
	CONSTRAINT fk_learner_transfer_from_institution_id_institution FOREIGN KEY(from_institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_learner_transfer_to_institution_id_institution FOREIGN KEY(to_institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_learner_transfer_new_enrolment_id_enrolment FOREIGN KEY(new_enrolment_id) REFERENCES acad.enrolment (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_learner_transfer_tenant_id_learner_id ON acad.learner_transfer (tenant_id, learner_id);

CREATE INDEX ix_learner_transfer_tenant_id_to_institution_id_status ON acad.learner_transfer (tenant_id, to_institution_id, status);

CREATE TABLE acad.nacoe_student (
	intake_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	enrolment_id BINARY(16) NOT NULL, 
	matric_number VARCHAR(48) NOT NULL, 
	status VARCHAR(9) NOT NULL, 
	service_person_id BINARY(16), 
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
	CONSTRAINT pk_nacoe_student PRIMARY KEY (id), 
	CONSTRAINT uq_nacoe_student_tenant_id_matric_number UNIQUE (tenant_id, matric_number), 
	CONSTRAINT uq_nacoe_student_tenant_id_enrolment_id UNIQUE (tenant_id, enrolment_id), 
	CONSTRAINT ck_nacoe_student_status CHECK (status IN ('admitted', 'withdrawn', 'graduated')), 
	CONSTRAINT fk_nacoe_student_intake_id_nacoe_intake FOREIGN KEY(intake_id) REFERENCES org.nacoe_intake (id), 
	CONSTRAINT fk_nacoe_student_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_nacoe_student_enrolment_id_enrolment FOREIGN KEY(enrolment_id) REFERENCES acad.enrolment (id), 
	CONSTRAINT fk_nacoe_student_service_person_id_service_person FOREIGN KEY(service_person_id) REFERENCES org.service_person (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_nacoe_student_tenant_id_intake_id ON acad.nacoe_student (tenant_id, intake_id);

CREATE INDEX ix_nacoe_student_tenant_id_learner_id ON acad.nacoe_student (tenant_id, learner_id);

CREATE INDEX ix_nacoe_student_tenant_id_service_person_id ON acad.nacoe_student (tenant_id, service_person_id);

CREATE TABLE acad.offering (
	institution_id BINARY(16) NOT NULL, 
	period_id BINARY(16) NOT NULL, 
	subject_id BINARY(16) NOT NULL, 
	class_group_id BINARY(16), 
	class_key VARCHAR(36) NOT NULL, 
	year_code VARCHAR(8) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	periods_per_week INTEGER, 
	units INTEGER, 
	capacity INTEGER, 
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
	CONSTRAINT pk_offering PRIMARY KEY (id), 
	CONSTRAINT uq_offering_tenant_id_period_id_subject_id_class_key UNIQUE (tenant_id, period_id, subject_id, class_key), 
	CONSTRAINT ck_offering_kind CHECK (kind IN ('core','elective','optional')), 
	CONSTRAINT ck_offering_periods CHECK (periods_per_week IS NULL OR periods_per_week BETWEEN 0 AND 20), 
	CONSTRAINT fk_offering_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_offering_period_id_academic_period FOREIGN KEY(period_id) REFERENCES acad.academic_period (id), 
	CONSTRAINT fk_offering_subject_id_subject FOREIGN KEY(subject_id) REFERENCES acad.subject (id), 
	CONSTRAINT fk_offering_class_group_id_class_group FOREIGN KEY(class_group_id) REFERENCES acad.class_group (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_offering_tenant_id_class_group_id ON acad.offering (tenant_id, class_group_id);

CREATE TABLE acad.report_card (
	learner_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	class_group_id BINARY(16) NOT NULL, 
	term_id BINARY(16) NOT NULL, 
	version INTEGER NOT NULL, 
	content JSON NOT NULL, 
	content_sha256 VARCHAR(64) NOT NULL, 
	published_by BINARY(16), 
	published_at DATETIME(6) NOT NULL, 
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
	CONSTRAINT pk_report_card PRIMARY KEY (id), 
	CONSTRAINT uq_report_card_tenant_id_learner_id_term_id_version UNIQUE (tenant_id, learner_id, term_id, version), 
	CONSTRAINT fk_report_card_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_report_card_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_report_card_class_group_id_class_group FOREIGN KEY(class_group_id) REFERENCES acad.class_group (id), 
	CONSTRAINT fk_report_card_term_id_academic_period FOREIGN KEY(term_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_report_card_tenant_id_class_group_id_term_id ON acad.report_card (tenant_id, class_group_id, term_id);

CREATE TABLE acad.scheme_topic (
	entry_id BINARY(16) NOT NULL, 
	term_no INTEGER NOT NULL, 
	week_no INTEGER NOT NULL, 
	position INTEGER NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	outcomes VARCHAR(1000), 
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
	CONSTRAINT pk_scheme_topic PRIMARY KEY (id), 
	CONSTRAINT uq_scheme_topic_tenant_id_entry_id_term_no_week_no_position UNIQUE (tenant_id, entry_id, term_no, week_no, position), 
	CONSTRAINT ck_scheme_topic_term_no CHECK (term_no BETWEEN 1 AND 3), 
	CONSTRAINT ck_scheme_topic_week_no CHECK (week_no BETWEEN 1 AND 16), 
	CONSTRAINT fk_scheme_topic_entry_id_curriculum_entry FOREIGN KEY(entry_id) REFERENCES acad.curriculum_entry (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_scheme_topic_tenant_id_entry_id_term_no ON acad.scheme_topic (tenant_id, entry_id, term_no);

CREATE TABLE acad.compliance_gap (
	class_result_id BINARY(16) NOT NULL, 
	subject_id BINARY(16), 
	subject VARCHAR(150), 
	kind VARCHAR(20) NOT NULL, 
	severity VARCHAR(6) NOT NULL, 
	reason VARCHAR(300) NOT NULL, 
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
	CONSTRAINT pk_compliance_gap PRIMARY KEY (id), 
	CONSTRAINT fk_compliance_gap_tenant_id_compliance_class FOREIGN KEY(tenant_id, class_result_id) REFERENCES acad.compliance_class (tenant_id, id), 
	CONSTRAINT fk_compliance_gap_tenant_id_subject FOREIGN KEY(tenant_id, subject_id) REFERENCES acad.subject (tenant_id, id), 
	CONSTRAINT ck_compliance_gap_severity CHECK (severity IN ('high','medium','low'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_compliance_gap_tenant_id_class_result_id ON acad.compliance_gap (tenant_id, class_result_id);

CREATE TABLE acad.exam_entry_subject (
	entry_id BINARY(16) NOT NULL, 
	subject_code VARCHAR(16) NOT NULL, 
	subject_name VARCHAR(120) NOT NULL, 
	grade VARCHAR(12), 
	score NUMERIC(7, 2), 
	offering_id BINARY(16), 
	untaught_reason VARCHAR(200), 
	untaught_by BINARY(16), 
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
	CONSTRAINT pk_exam_entry_subject PRIMARY KEY (id), 
	CONSTRAINT uq_exam_entry_subject_tenant_id_entry_id_subject_code UNIQUE (tenant_id, entry_id, subject_code), 
	CONSTRAINT fk_exam_entry_subject_entry_id_exam_entry FOREIGN KEY(entry_id) REFERENCES acad.exam_entry (id), 
	CONSTRAINT fk_exam_entry_subject_offering_id_offering FOREIGN KEY(offering_id) REFERENCES acad.offering (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE acad.exam_paper (
	institution_id BINARY(16) NOT NULL, 
	offering_id BINARY(16) NOT NULL, 
	term_id BINARY(16) NOT NULL, 
	starts_at DATETIME(6) NOT NULL, 
	duration_minutes INTEGER NOT NULL, 
	room_id BINARY(16), 
	invigilator_staff_id BINARY(16), 
	status VARCHAR(10) NOT NULL, 
	note VARCHAR(200), 
	component VARCHAR(8), 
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
	CONSTRAINT pk_exam_paper PRIMARY KEY (id), 
	CONSTRAINT ck_exam_paper_duration CHECK (duration_minutes BETWEEN 10 AND 360), 
	CONSTRAINT ck_exam_paper_status CHECK (status IN ('scheduled','cancelled')), 
	CONSTRAINT fk_exam_paper_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_exam_paper_offering_id_offering FOREIGN KEY(offering_id) REFERENCES acad.offering (id), 
	CONSTRAINT fk_exam_paper_term_id_academic_period FOREIGN KEY(term_id) REFERENCES acad.academic_period (id), 
	CONSTRAINT fk_exam_paper_room_id_room FOREIGN KEY(room_id) REFERENCES acad.room (id), 
	CONSTRAINT fk_exam_paper_invigilator_staff_id_staff FOREIGN KEY(invigilator_staff_id) REFERENCES acad.staff (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_exam_paper_tenant_id_institution_id_starts_at ON acad.exam_paper (tenant_id, institution_id, starts_at);

CREATE TABLE acad.learner_transfer_record (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	transfer_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	from_institution_id BINARY(16) NOT NULL, 
	to_institution_id BINARY(16) NOT NULL, 
	content JSON NOT NULL, 
	content_sha256 VARCHAR(64) NOT NULL, 
	compiled_by BINARY(16), 
	compiled_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_learner_transfer_record PRIMARY KEY (id), 
	CONSTRAINT uq_learner_transfer_record_transfer_id UNIQUE (transfer_id), 
	CONSTRAINT fk_learner_transfer_record_transfer_id_learner_transfer FOREIGN KEY(transfer_id) REFERENCES acad.learner_transfer (id), 
	CONSTRAINT fk_learner_transfer_record_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_learner_transfer_record_from_institution_id_institution FOREIGN KEY(from_institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_learner_transfer_record_to_institution_id_institution FOREIGN KEY(to_institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_learner_transfer_record_tenant_id_learner_id ON acad.learner_transfer_record (tenant_id, learner_id);

CREATE TABLE acad.lesson_plan (
	institution_id BINARY(16) NOT NULL, 
	offering_id BINARY(16) NOT NULL, 
	topic_id BINARY(16) NOT NULL, 
	term_id BINARY(16) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	objectives VARCHAR(2000) NOT NULL, 
	activities VARCHAR(4000) NOT NULL, 
	resources VARCHAR(1000), 
	assessment VARCHAR(1000), 
	author_user_id BINARY(16), 
	submitted_at DATETIME(6), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(500), 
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
	CONSTRAINT pk_lesson_plan PRIMARY KEY (id), 
	CONSTRAINT uq_lesson_plan_tenant_id_offering_id_topic_id_term_id UNIQUE (tenant_id, offering_id, topic_id, term_id), 
	CONSTRAINT ck_lesson_plan_status CHECK (status IN ('draft','submitted','approved','returned')), 
	CONSTRAINT fk_lesson_plan_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_lesson_plan_offering_id_offering FOREIGN KEY(offering_id) REFERENCES acad.offering (id), 
	CONSTRAINT fk_lesson_plan_topic_id_scheme_topic FOREIGN KEY(topic_id) REFERENCES acad.scheme_topic (id), 
	CONSTRAINT fk_lesson_plan_term_id_academic_period FOREIGN KEY(term_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_lesson_plan_tenant_id_institution_id_status ON acad.lesson_plan (tenant_id, institution_id, status);

CREATE TABLE acad.posting_transfer (
	posting_id BINARY(16) NOT NULL, 
	ward_id BINARY(16) NOT NULL, 
	transfer_id BINARY(16) NOT NULL, 
	to_institution_id BINARY(16) NOT NULL, 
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
	CONSTRAINT pk_posting_transfer PRIMARY KEY (id), 
	CONSTRAINT uq_posting_transfer_tenant_id_transfer_id UNIQUE (tenant_id, transfer_id), 
	CONSTRAINT fk_posting_transfer_posting_id_posting_order FOREIGN KEY(posting_id) REFERENCES org.posting_order (id), 
	CONSTRAINT fk_posting_transfer_ward_id_army_ward FOREIGN KEY(ward_id) REFERENCES acad.army_ward (id), 
	CONSTRAINT fk_posting_transfer_transfer_id_learner_transfer FOREIGN KEY(transfer_id) REFERENCES acad.learner_transfer (id), 
	CONSTRAINT fk_posting_transfer_to_institution_id_institution FOREIGN KEY(to_institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_posting_transfer_tenant_id_posting_id ON acad.posting_transfer (tenant_id, posting_id);

CREATE INDEX ix_posting_transfer_tenant_id_to_institution_id ON acad.posting_transfer (tenant_id, to_institution_id);

CREATE INDEX ix_posting_transfer_tenant_id_ward_id ON acad.posting_transfer (tenant_id, ward_id);

CREATE TABLE acad.result_sheet (
	institution_id BINARY(16) NOT NULL, 
	offering_id BINARY(16) NOT NULL, 
	term_id BINARY(16) NOT NULL, 
	rules JSON NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	submitted_by BINARY(16), 
	submitted_at DATETIME(6), 
	approved_by BINARY(16), 
	approved_at DATETIME(6), 
	return_note VARCHAR(500), 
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
	CONSTRAINT pk_result_sheet PRIMARY KEY (id), 
	CONSTRAINT uq_result_sheet_tenant_id_offering_id_term_id UNIQUE (tenant_id, offering_id, term_id), 
	CONSTRAINT ck_result_sheet_status CHECK (status IN ('open','submitted','approved')), 
	CONSTRAINT fk_result_sheet_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_result_sheet_offering_id_offering FOREIGN KEY(offering_id) REFERENCES acad.offering (id), 
	CONSTRAINT fk_result_sheet_term_id_academic_period FOREIGN KEY(term_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_result_sheet_tenant_id_institution_id_term_id ON acad.result_sheet (tenant_id, institution_id, term_id);

CREATE TABLE acad.subject_registration (
	enrolment_id BINARY(16) NOT NULL, 
	offering_id BINARY(16) NOT NULL, 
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
	CONSTRAINT pk_subject_registration PRIMARY KEY (id), 
	CONSTRAINT uq_subject_registration_tenant_id_enrolment_id_offering_id UNIQUE (tenant_id, enrolment_id, offering_id), 
	CONSTRAINT ck_subject_registration_status CHECK (status IN ('registered','dropped')), 
	CONSTRAINT fk_subject_registration_enrolment_id_enrolment FOREIGN KEY(enrolment_id) REFERENCES acad.enrolment (id), 
	CONSTRAINT fk_subject_registration_offering_id_offering FOREIGN KEY(offering_id) REFERENCES acad.offering (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_subject_registration_tenant_id_offering_id ON acad.subject_registration (tenant_id, offering_id);

CREATE TABLE acad.teaching_assignment (
	offering_id BINARY(16) NOT NULL, 
	staff_id BINARY(16) NOT NULL, 
	`role` VARCHAR(10) NOT NULL, 
	valid_from DATE NOT NULL, 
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
	CONSTRAINT pk_teaching_assignment PRIMARY KEY (id), 
	CONSTRAINT ck_teaching_assignment_role CHECK (role IN ('lead','assistant')), 
	CONSTRAINT ck_teaching_assignment_dates CHECK (valid_to IS NULL OR valid_to >= valid_from), 
	CONSTRAINT fk_teaching_assignment_offering_id_offering FOREIGN KEY(offering_id) REFERENCES acad.offering (id), 
	CONSTRAINT fk_teaching_assignment_staff_id_staff FOREIGN KEY(staff_id) REFERENCES acad.staff (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_teaching_assignment_tenant_id_offering_id ON acad.teaching_assignment (tenant_id, offering_id);

CREATE INDEX ix_teaching_assignment_tenant_id_staff_id ON acad.teaching_assignment (tenant_id, staff_id);

CREATE TABLE acad.lesson_plan_event (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	plan_id BINARY(16) NOT NULL, 
	action VARCHAR(10) NOT NULL, 
	note VARCHAR(500), 
	content_sha256 VARCHAR(64) NOT NULL, 
	by_user BINARY(16), 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_lesson_plan_event PRIMARY KEY (id), 
	CONSTRAINT fk_lesson_plan_event_plan_id_lesson_plan FOREIGN KEY(plan_id) REFERENCES acad.lesson_plan (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_lesson_plan_event_tenant_id_plan_id ON acad.lesson_plan_event (tenant_id, plan_id);

CREATE TABLE acad.score (
	sheet_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	enrolment_id BINARY(16) NOT NULL, 
	component VARCHAR(8) NOT NULL, 
	score NUMERIC(5, 2), 
	absent BOOL NOT NULL, 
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
	CONSTRAINT pk_score PRIMARY KEY (id), 
	CONSTRAINT uq_score_tenant_id_sheet_id_learner_id_component UNIQUE (tenant_id, sheet_id, learner_id, component), 
	CONSTRAINT ck_score_score CHECK (score IS NULL OR score >= 0), 
	CONSTRAINT fk_score_sheet_id_result_sheet FOREIGN KEY(sheet_id) REFERENCES acad.result_sheet (id), 
	CONSTRAINT fk_score_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_score_enrolment_id_enrolment FOREIGN KEY(enrolment_id) REFERENCES acad.enrolment (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_score_tenant_id_learner_id ON acad.score (tenant_id, learner_id);

CREATE TABLE acad.sheet_event (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	sheet_id BINARY(16) NOT NULL, 
	action VARCHAR(10) NOT NULL, 
	by_user BINARY(16), 
	at DATETIME(6) NOT NULL, 
	note VARCHAR(500), 
	CONSTRAINT pk_sheet_event PRIMARY KEY (id), 
	CONSTRAINT ck_sheet_event_action CHECK (action IN ('submitted','approved','returned','reopened')), 
	CONSTRAINT fk_sheet_event_sheet_id_result_sheet FOREIGN KEY(sheet_id) REFERENCES acad.result_sheet (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_sheet_event_tenant_id_sheet_id ON acad.sheet_event (tenant_id, sheet_id);
