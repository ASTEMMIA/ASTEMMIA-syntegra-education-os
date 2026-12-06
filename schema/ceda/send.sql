-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS send;

CREATE TABLE send.send_profile (
	institution_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	primary_need VARCHAR(18) NOT NULL, 
	other_needs JSON NOT NULL, 
	stage VARCHAR(14) NOT NULL, 
	status VARCHAR(6) NOT NULL, 
	identified_on DATE NOT NULL, 
	background_enc BLOB, 
	opened_by BINARY(16), 
	closed_on DATE, 
	closed_by BINARY(16), 
	closed_reason VARCHAR(500), 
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
	CONSTRAINT pk_send_profile PRIMARY KEY (id), 
	CONSTRAINT ck_send_profile_primary_need CHECK (primary_need IN ('learning','specific_learning','speech_language','autism','social_emotional','hearing','vision','multi_sensory','physical','medical','other')), 
	CONSTRAINT ck_send_profile_stage CHECK (stage IN ('monitoring','school_support','statutory_plan')), 
	CONSTRAINT ck_send_profile_status CHECK (status IN ('open','closed')), 
	CONSTRAINT ck_send_profile_closed CHECK (status <> 'closed' OR (closed_on IS NOT NULL AND closed_reason IS NOT NULL)), 
	CONSTRAINT fk_send_profile_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_send_profile_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_send_profile_tenant_id_institution_id_status ON send.send_profile (tenant_id, institution_id, status);

CREATE INDEX ix_send_profile_tenant_id_learner_id_status ON send.send_profile (tenant_id, learner_id, status);

CREATE TABLE send.access_arrangement (
	profile_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	extra_time_percent INTEGER, 
	evidence VARCHAR(500) NOT NULL, 
	starts_on DATE NOT NULL, 
	ends_on DATE, 
	approved_by BINARY(16), 
	ended_at DATETIME(6), 
	ended_by BINARY(16), 
	end_reason VARCHAR(500), 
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
	CONSTRAINT pk_access_arrangement PRIMARY KEY (id), 
	CONSTRAINT ck_access_arrangement_kind CHECK (kind IN ('extra_time','reader','scribe','separate_room','rest_breaks','word_processor','enlarged_papers','braille','sign_interpreter','other')), 
	CONSTRAINT ck_access_arrangement_extra_time CHECK (kind <> 'extra_time' OR extra_time_percent BETWEEN 5 AND 100), 
	CONSTRAINT ck_access_arrangement_end_reason CHECK (ended_at IS NULL OR end_reason IS NOT NULL), 
	CONSTRAINT fk_access_arrangement_profile_id_send_profile FOREIGN KEY(profile_id) REFERENCES send.send_profile (id), 
	CONSTRAINT fk_access_arrangement_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_access_arrangement_tenant_id_learner_id_ended_at ON send.access_arrangement (tenant_id, learner_id, ended_at);

CREATE INDEX ix_access_arrangement_tenant_id_profile_id ON send.access_arrangement (tenant_id, profile_id);

CREATE TABLE send.adjustment (
	profile_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	category VARCHAR(13) NOT NULL, 
	teacher_text VARCHAR(500) NOT NULL, 
	starts_on DATE NOT NULL, 
	ends_on DATE, 
	added_by BINARY(16), 
	ended_at DATETIME(6), 
	ended_by BINARY(16), 
	end_reason VARCHAR(500), 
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
	CONSTRAINT pk_adjustment PRIMARY KEY (id), 
	CONSTRAINT ck_adjustment_category CHECK (category IN ('seating','instructions','materials','time','movement','sensory','communication','assessment','personal_care','other')), 
	CONSTRAINT ck_adjustment_end_reason CHECK (ended_at IS NULL OR end_reason IS NOT NULL), 
	CONSTRAINT fk_adjustment_profile_id_send_profile FOREIGN KEY(profile_id) REFERENCES send.send_profile (id), 
	CONSTRAINT fk_adjustment_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_adjustment_tenant_id_learner_id_ended_at ON send.adjustment (tenant_id, learner_id, ended_at);

CREATE INDEX ix_adjustment_tenant_id_profile_id ON send.adjustment (tenant_id, profile_id);

CREATE TABLE send.profile_access (
	profile_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	mode VARCHAR(8) NOT NULL, 
	purpose VARCHAR(500), 
	at DATETIME(6) NOT NULL, 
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
	CONSTRAINT pk_profile_access PRIMARY KEY (id), 
	CONSTRAINT ck_profile_access_mode CHECK (mode IN ('senco','purpose','approval','handover','parent')), 
	CONSTRAINT fk_profile_access_profile_id_send_profile FOREIGN KEY(profile_id) REFERENCES send.send_profile (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_profile_access_tenant_id_profile_id_at ON send.profile_access (tenant_id, profile_id, at);

CREATE TABLE send.specialist_involvement (
	profile_id BINARY(16) NOT NULL, 
	agency VARCHAR(24) NOT NULL, 
	professional VARCHAR(200) NOT NULL, 
	started_on DATE NOT NULL, 
	ended_on DATE, 
	note VARCHAR(500), 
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
	CONSTRAINT pk_specialist_involvement PRIMARY KEY (id), 
	CONSTRAINT ck_specialist_involvement_agency CHECK (agency IN ('educational_psychologist','speech_therapist','occupational_therapist','physiotherapist','audiologist','eye_specialist','doctor','social_welfare','special_school_outreach','other')), 
	CONSTRAINT fk_specialist_involvement_profile_id_send_profile FOREIGN KEY(profile_id) REFERENCES send.send_profile (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_specialist_involvement_tenant_id_profile_id ON send.specialist_involvement (tenant_id, profile_id);

CREATE TABLE send.support_plan (
	profile_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	version INTEGER NOT NULL, 
	kind VARCHAR(9) NOT NULL, 
	outcomes JSON NOT NULL, 
	provision VARCHAR(2000) NOT NULL, 
	starts_on DATE NOT NULL, 
	review_due DATE NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	written_by BINARY(16), 
	submitted_at DATETIME(6), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(500), 
	content_sha256 VARCHAR(64), 
	parents_told_at DATETIME(6), 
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
	CONSTRAINT pk_support_plan PRIMARY KEY (id), 
	CONSTRAINT ck_support_plan_kind CHECK (kind IN ('iep','isp','statutory')), 
	CONSTRAINT ck_support_plan_status CHECK (status IN ('draft','submitted','returned','active','superseded','ended')), 
	CONSTRAINT ck_support_plan_version CHECK (version >= 1), 
	CONSTRAINT fk_support_plan_profile_id_send_profile FOREIGN KEY(profile_id) REFERENCES send.send_profile (id), 
	CONSTRAINT fk_support_plan_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_support_plan_tenant_id_institution_id_status_review_due ON send.support_plan (tenant_id, institution_id, status, review_due);

CREATE UNIQUE INDEX ix_support_plan_tenant_id_profile_id_version ON send.support_plan (tenant_id, profile_id, version);

CREATE TABLE send.plan_review (
	plan_id BINARY(16) NOT NULL, 
	held_on DATE NOT NULL, 
	progress JSON NOT NULL, 
	parent_views VARCHAR(1000), 
	learner_views VARCHAR(1000), 
	notes_enc BLOB, 
	next_review_due DATE NOT NULL, 
	content_sha256 VARCHAR(64) NOT NULL, 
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
	CONSTRAINT pk_plan_review PRIMARY KEY (id), 
	CONSTRAINT fk_plan_review_plan_id_support_plan FOREIGN KEY(plan_id) REFERENCES send.support_plan (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_plan_review_tenant_id_plan_id_held_on ON send.plan_review (tenant_id, plan_id, held_on);

CREATE TABLE send.profile_handover (
	profile_id BINARY(16) NOT NULL, 
	from_institution_id BINARY(16) NOT NULL, 
	to_institution_id BINARY(16) NOT NULL, 
	transfer_id BINARY(16) NOT NULL, 
	note VARCHAR(1000), 
	sent_by BINARY(16) NOT NULL, 
	sent_at DATETIME(6) NOT NULL, 
	status VARCHAR(9) NOT NULL, 
	accepted_by BINARY(16), 
	accepted_at DATETIME(6), 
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
	CONSTRAINT pk_profile_handover PRIMARY KEY (id), 
	CONSTRAINT ck_profile_handover_status CHECK (status IN ('sent','accepted','withdrawn')), 
	CONSTRAINT fk_profile_handover_profile_id_send_profile FOREIGN KEY(profile_id) REFERENCES send.send_profile (id), 
	CONSTRAINT fk_profile_handover_from_institution_id_institution FOREIGN KEY(from_institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_profile_handover_to_institution_id_institution FOREIGN KEY(to_institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_profile_handover_transfer_id_learner_transfer FOREIGN KEY(transfer_id) REFERENCES acad.learner_transfer (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_profile_handover_tenant_id_profile_id ON send.profile_handover (tenant_id, profile_id);

CREATE INDEX ix_profile_handover_tenant_id_to_institution_id_status ON send.profile_handover (tenant_id, to_institution_id, status);
