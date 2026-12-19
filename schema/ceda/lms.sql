-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS lms;

CREATE TABLE lms.rubric (
	institution_id BINARY(16) NOT NULL, 
	title VARCHAR(160) NOT NULL, 
	description VARCHAR(1000), 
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
	CONSTRAINT pk_rubric PRIMARY KEY (id), 
	CONSTRAINT fk_rubric_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_rubric_tenant_id_institution_id ON lms.rubric (tenant_id, institution_id);

CREATE TABLE lms.rubric_criterion (
	rubric_id BINARY(16) NOT NULL, 
	position INTEGER NOT NULL, 
	title VARCHAR(160) NOT NULL, 
	levels JSON NOT NULL, 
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
	CONSTRAINT pk_rubric_criterion PRIMARY KEY (id), 
	CONSTRAINT uq_rubric_criterion_rubric_id_position UNIQUE (rubric_id, position), 
	CONSTRAINT fk_rubric_criterion_rubric_id_rubric FOREIGN KEY(rubric_id) REFERENCES lms.rubric (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE lms.course (
	institution_id BINARY(16) NOT NULL, 
	offering_id BINARY(16) NOT NULL, 
	title VARCHAR(160) NOT NULL, 
	description VARCHAR(1000), 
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
	CONSTRAINT pk_course PRIMARY KEY (id), 
	CONSTRAINT uq_course_tenant_id_offering_id UNIQUE (tenant_id, offering_id), 
	CONSTRAINT ck_course_status CHECK (status IN ('active','archived')), 
	CONSTRAINT fk_course_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_course_offering_id_offering FOREIGN KEY(offering_id) REFERENCES acad.offering (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_course_tenant_id_institution_id ON lms.course (tenant_id, institution_id);

CREATE TABLE lms.assignment (
	course_id BINARY(16) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	instructions TEXT NOT NULL, 
	due_at DATETIME(6) NOT NULL, 
	late_policy VARCHAR(8) NOT NULL, 
	max_score NUMERIC(6, 2) NOT NULL, 
	rubric_id BINARY(16), 
	term_id BINARY(16), 
	component VARCHAR(8), 
	status VARCHAR(8) NOT NULL, 
	set_at DATETIME(6), 
	set_by BINARY(16), 
	time_limit_minutes INTEGER, 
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
	CONSTRAINT pk_assignment PRIMARY KEY (id), 
	CONSTRAINT ck_assignment_status CHECK (status IN ('draft','set','closed')), 
	CONSTRAINT ck_assignment_late_policy CHECK (late_policy IN ('accept','refuse')), 
	CONSTRAINT ck_assignment_max_score CHECK (max_score > 0), 
	CONSTRAINT ck_assignment_component_term CHECK (component IS NULL OR term_id IS NOT NULL), 
	CONSTRAINT fk_assignment_course_id_course FOREIGN KEY(course_id) REFERENCES lms.course (id), 
	CONSTRAINT fk_assignment_rubric_id_rubric FOREIGN KEY(rubric_id) REFERENCES lms.rubric (id), 
	CONSTRAINT fk_assignment_term_id_academic_period FOREIGN KEY(term_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_assignment_tenant_id_course_id ON lms.assignment (tenant_id, course_id);

CREATE TABLE lms.learning_resource (
	course_id BINARY(16) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	note VARCHAR(1000), 
	url VARCHAR(1000), 
	filename VARCHAR(255), 
	mime VARCHAR(100), 
	size BIGINT, 
	sha256 VARCHAR(64), 
	blob_key VARCHAR(255), 
	scan_status VARCHAR(8), 
	published BOOL NOT NULL, 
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
	CONSTRAINT pk_learning_resource PRIMARY KEY (id), 
	CONSTRAINT ck_learning_resource_kind CHECK (kind IN ('document','link','video')), 
	CONSTRAINT ck_learning_resource_scan CHECK (scan_status IS NULL OR scan_status IN ('clean','pending','infected')), 
	CONSTRAINT ck_learning_resource_target CHECK ((kind = 'document' AND blob_key IS NOT NULL AND url IS NULL) OR (kind <> 'document' AND url IS NOT NULL AND blob_key IS NULL)), 
	CONSTRAINT fk_learning_resource_course_id_course FOREIGN KEY(course_id) REFERENCES lms.course (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_learning_resource_scan_status ON lms.learning_resource (scan_status);

CREATE INDEX ix_learning_resource_tenant_id_course_id ON lms.learning_resource (tenant_id, course_id);

CREATE TABLE lms.lecture (
	course_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	note VARCHAR(1000), 
	delivery VARCHAR(9) NOT NULL, 
	starts_at DATETIME(6) NOT NULL, 
	ends_at DATETIME(6) NOT NULL, 
	room VARCHAR(120), 
	provider VARCHAR(8), 
	join_url VARCHAR(500), 
	status VARCHAR(9) NOT NULL, 
	started_at DATETIME(6), 
	ended_at DATETIME(6), 
	recording_url VARCHAR(500), 
	cancel_reason VARCHAR(500), 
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
	CONSTRAINT pk_lecture PRIMARY KEY (id), 
	CONSTRAINT ck_lecture_delivery CHECK (delivery IN ('classroom','online','hybrid')), 
	CONSTRAINT ck_lecture_status CHECK (status IN ('scheduled','live','ended','cancelled')), 
	CONSTRAINT ck_lecture_provider CHECK (provider IS NULL OR provider IN ('platform','zoom','teams','meet','other')), 
	CONSTRAINT ck_lecture_online CHECK ((delivery = 'classroom' AND join_url IS NULL) OR (delivery <> 'classroom' AND join_url IS NOT NULL AND provider IS NOT NULL)), 
	CONSTRAINT ck_lecture_times CHECK (ends_at > starts_at), 
	CONSTRAINT fk_lecture_course_id_course FOREIGN KEY(course_id) REFERENCES lms.course (id), 
	CONSTRAINT fk_lecture_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_lecture_tenant_id_course_id_starts_at ON lms.lecture (tenant_id, course_id, starts_at);

CREATE INDEX ix_lecture_tenant_id_institution_id_starts_at ON lms.lecture (tenant_id, institution_id, starts_at);

CREATE TABLE lms.lecture_attendance (
	lecture_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	mode VARCHAR(7) NOT NULL, 
	joined_at DATETIME(6) NOT NULL, 
	left_at DATETIME(6), 
	recorded_by BINARY(16), 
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
	CONSTRAINT pk_lecture_attendance PRIMARY KEY (id), 
	CONSTRAINT uq_lecture_attendance_lecture_id_learner_id UNIQUE (lecture_id, learner_id), 
	CONSTRAINT ck_lecture_attendance_mode CHECK (mode IN ('in_room','online')), 
	CONSTRAINT fk_lecture_attendance_lecture_id_lecture FOREIGN KEY(lecture_id) REFERENCES lms.lecture (id), 
	CONSTRAINT fk_lecture_attendance_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_lecture_attendance_tenant_id_learner_id ON lms.lecture_attendance (tenant_id, learner_id);

CREATE TABLE lms.lms_event (
	assignment_id BINARY(16) NOT NULL, 
	learner_id BINARY(16), 
	kind VARCHAR(10) NOT NULL, 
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
	CONSTRAINT pk_lms_event PRIMARY KEY (id), 
	CONSTRAINT ck_lms_event_kind CHECK (kind IN ('set','closed','submitted','resubmit','graded','released','posted')), 
	CONSTRAINT fk_lms_event_assignment_id_assignment FOREIGN KEY(assignment_id) REFERENCES lms.assignment (id), 
	CONSTRAINT fk_lms_event_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_lms_event_tenant_id_assignment_id ON lms.lms_event (tenant_id, assignment_id);

CREATE TABLE lms.submission (
	assignment_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	version_no INTEGER NOT NULL, 
	submitted_at DATETIME(6) NOT NULL, 
	submitted_by BINARY(16), 
	text TEXT, 
	files JSON NOT NULL, 
	scan_pending BOOL NOT NULL, 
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
	CONSTRAINT pk_submission PRIMARY KEY (id), 
	CONSTRAINT uq_submission_assignment_id_learner_id_version_no UNIQUE (assignment_id, learner_id, version_no), 
	CONSTRAINT ck_submission_status CHECK (status IN ('submitted','late','resubmit','graded')), 
	CONSTRAINT fk_submission_assignment_id_assignment FOREIGN KEY(assignment_id) REFERENCES lms.assignment (id), 
	CONSTRAINT fk_submission_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_submission_scan_pending ON lms.submission (scan_pending);

CREATE INDEX ix_submission_tenant_id_learner_id ON lms.submission (tenant_id, learner_id);

CREATE TABLE lms.test_attempt (
	assignment_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	seed VARCHAR(32) NOT NULL, 
	started_at DATETIME(6) NOT NULL, 
	deadline DATETIME(6) NOT NULL, 
	answers JSON NOT NULL, 
	submitted_at DATETIME(6), 
	score NUMERIC(6, 2), 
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
	CONSTRAINT pk_test_attempt PRIMARY KEY (id), 
	CONSTRAINT uq_test_attempt_assignment_id_learner_id UNIQUE (assignment_id, learner_id), 
	CONSTRAINT fk_test_attempt_assignment_id_assignment FOREIGN KEY(assignment_id) REFERENCES lms.assignment (id), 
	CONSTRAINT fk_test_attempt_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE lms.test_question (
	assignment_id BINARY(16) NOT NULL, 
	position INTEGER NOT NULL, 
	stem TEXT NOT NULL, 
	options JSON NOT NULL, 
	answer INTEGER NOT NULL, 
	marks NUMERIC(6, 2) NOT NULL, 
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
	CONSTRAINT pk_test_question PRIMARY KEY (id), 
	CONSTRAINT uq_test_question_assignment_id_position UNIQUE (assignment_id, position), 
	CONSTRAINT ck_test_question_marks CHECK (marks > 0), 
	CONSTRAINT fk_test_question_assignment_id_assignment FOREIGN KEY(assignment_id) REFERENCES lms.assignment (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE lms.grade (
	assignment_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	submission_id BINARY(16), 
	score NUMERIC(6, 2) NOT NULL, 
	rubric_scores JSON NOT NULL, 
	feedback VARCHAR(2000), 
	status VARCHAR(8) NOT NULL, 
	graded_by BINARY(16), 
	graded_at DATETIME(6) NOT NULL, 
	released_at DATETIME(6), 
	posted_at DATETIME(6), 
	posted_score NUMERIC(5, 2), 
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
	CONSTRAINT pk_grade PRIMARY KEY (id), 
	CONSTRAINT uq_grade_assignment_id_learner_id UNIQUE (assignment_id, learner_id), 
	CONSTRAINT ck_grade_status CHECK (status IN ('draft','released')), 
	CONSTRAINT ck_grade_score CHECK (score >= 0), 
	CONSTRAINT fk_grade_assignment_id_assignment FOREIGN KEY(assignment_id) REFERENCES lms.assignment (id), 
	CONSTRAINT fk_grade_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_grade_submission_id_submission FOREIGN KEY(submission_id) REFERENCES lms.submission (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_grade_tenant_id_learner_id ON lms.grade (tenant_id, learner_id);
