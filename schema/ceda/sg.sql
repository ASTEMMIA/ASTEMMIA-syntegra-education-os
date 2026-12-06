-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS sg;

CREATE TABLE sg.safeguarding_case (
	reference VARCHAR(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	risk VARCHAR(8) NOT NULL, 
	opened_at DATETIME(6) NOT NULL, 
	closed_at DATETIME(6), 
	closure_reason VARCHAR(500), 
	legal_hold BOOL NOT NULL, 
	legal_hold_reason VARCHAR(500), 
	retain_until DATE, 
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
	CONSTRAINT pk_safeguarding_case PRIMARY KEY (id), 
	CONSTRAINT uq_safeguarding_case_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT ck_safeguarding_case_status CHECK (status IN ('open','referred','monitoring','closed')), 
	CONSTRAINT ck_safeguarding_case_risk CHECK (risk IN ('low','medium','high','critical')), 
	CONSTRAINT ck_safeguarding_case_closed CHECK (status <> 'closed' OR closed_at IS NOT NULL), 
	CONSTRAINT fk_safeguarding_case_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_safeguarding_case_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_safeguarding_case_tenant_id_institution_id_status ON sg.safeguarding_case (tenant_id, institution_id, status);

CREATE INDEX ix_safeguarding_case_tenant_id_learner_id ON sg.safeguarding_case (tenant_id, learner_id);

CREATE TABLE sg.break_glass (
	case_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	opened_at DATETIME(6) NOT NULL, 
	expires_at DATETIME(6) NOT NULL, 
	reviewed_by BINARY(16), 
	reviewed_at DATETIME(6), 
	review_note VARCHAR(500), 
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
	CONSTRAINT pk_break_glass PRIMARY KEY (id), 
	CONSTRAINT fk_break_glass_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_break_glass_tenant_id_case_id_expires_at ON sg.break_glass (tenant_id, case_id, expires_at);

CREATE INDEX ix_break_glass_tenant_id_user_id_expires_at ON sg.break_glass (tenant_id, user_id, expires_at);

CREATE TABLE sg.case_access (
	case_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	action VARCHAR(11) NOT NULL, 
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
	CONSTRAINT pk_case_access PRIMARY KEY (id), 
	CONSTRAINT ck_case_access_action CHECK (action IN ('view','break_glass')), 
	CONSTRAINT fk_case_access_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_case_access_tenant_id_case_id_at ON sg.case_access (tenant_id, case_id, at);

CREATE INDEX ix_case_access_tenant_id_user_id_at ON sg.case_access (tenant_id, user_id, at);

CREATE TABLE sg.case_entry (
	case_id BINARY(16) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	occurred_at DATETIME(6) NOT NULL, 
	body_enc BLOB NOT NULL, 
	content_sha256 VARCHAR(64) NOT NULL, 
	recorded_by BINARY(16), 
	recorded_at DATETIME(6) NOT NULL, 
	corrects_id BINARY(16), 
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
	CONSTRAINT pk_case_entry PRIMARY KEY (id), 
	CONSTRAINT ck_case_entry_kind CHECK (kind IN ('note','action','meeting','contact','decision','concern','referral','disclosure','handover','status')), 
	CONSTRAINT fk_case_entry_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id), 
	CONSTRAINT fk_case_entry_corrects_id_case_entry FOREIGN KEY(corrects_id) REFERENCES sg.case_entry (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_case_entry_tenant_id_case_id_occurred_at ON sg.case_entry (tenant_id, case_id, occurred_at);

CREATE TABLE sg.case_member (
	case_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	`role` VARCHAR(6) NOT NULL, 
	added_by BINARY(16), 
	added_at DATETIME(6) NOT NULL, 
	removed_at DATETIME(6), 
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
	CONSTRAINT pk_case_member PRIMARY KEY (id), 
	CONSTRAINT ck_case_member_role CHECK (role IN ('lead','deputy')), 
	CONSTRAINT fk_case_member_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_case_member_tenant_id_case_id_removed_at ON sg.case_member (tenant_id, case_id, removed_at);

CREATE INDEX ix_case_member_tenant_id_user_id_removed_at ON sg.case_member (tenant_id, user_id, removed_at);

CREATE TABLE sg.concern (
	institution_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	reporter_id BINARY(16) NOT NULL, 
	raised_at DATETIME(6) NOT NULL, 
	category VARCHAR(14) NOT NULL, 
	immediate_danger BOOL NOT NULL, 
	body_enc BLOB NOT NULL, 
	context JSON, 
	status VARCHAR(18) NOT NULL, 
	case_id BINARY(16), 
	triaged_by BINARY(16), 
	triaged_at DATETIME(6), 
	triage_reason VARCHAR(500), 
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
	CONSTRAINT pk_concern PRIMARY KEY (id), 
	CONSTRAINT ck_concern_category CHECK (category IN ('physical','emotional','sexual','neglect','online','bullying','self_harm','exploitation','other')), 
	CONSTRAINT ck_concern_status CHECK (status IN ('new','linked','no_further_action')), 
	CONSTRAINT fk_concern_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_concern_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_concern_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_concern_tenant_id_institution_id_status ON sg.concern (tenant_id, institution_id, status);

CREATE INDEX ix_concern_tenant_id_learner_id ON sg.concern (tenant_id, learner_id);

CREATE TABLE sg.disclosure (
	case_id BINARY(16) NOT NULL, 
	recipient_kind VARCHAR(8) NOT NULL, 
	recipient VARCHAR(200) NOT NULL, 
	decision VARCHAR(8) NOT NULL, 
	what VARCHAR(500) NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	decided_by BINARY(16) NOT NULL, 
	decided_at DATETIME(6) NOT NULL, 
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
	CONSTRAINT pk_disclosure PRIMARY KEY (id), 
	CONSTRAINT ck_disclosure_recipient_kind CHECK (recipient_kind IN ('parent','agency','court','other')), 
	CONSTRAINT ck_disclosure_decision CHECK (decision IN ('release','withhold')), 
	CONSTRAINT fk_disclosure_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_disclosure_tenant_id_case_id ON sg.disclosure (tenant_id, case_id);

CREATE TABLE sg.referral (
	case_id BINARY(16) NOT NULL, 
	agency VARCHAR(14) NOT NULL, 
	agency_name VARCHAR(200) NOT NULL, 
	sent_on DATE NOT NULL, 
	their_reference VARCHAR(64), 
	outcome VARCHAR(500), 
	outcome_on DATE, 
	referred_by BINARY(16), 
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
	CONSTRAINT pk_referral PRIMARY KEY (id), 
	CONSTRAINT ck_referral_agency CHECK (agency IN ('police','social_welfare','health','naptip','court','ngo','other')), 
	CONSTRAINT fk_referral_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_referral_tenant_id_case_id ON sg.referral (tenant_id, case_id);

CREATE TABLE sg.handover (
	case_id BINARY(16) NOT NULL, 
	from_institution_id BINARY(16) NOT NULL, 
	to_institution_id BINARY(16) NOT NULL, 
	transfer_id BINARY(16) NOT NULL, 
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
	CONSTRAINT pk_handover PRIMARY KEY (id), 
	CONSTRAINT ck_handover_status CHECK (status IN ('sent','accepted','withdrawn')), 
	CONSTRAINT fk_handover_case_id_safeguarding_case FOREIGN KEY(case_id) REFERENCES sg.safeguarding_case (id), 
	CONSTRAINT fk_handover_from_institution_id_institution FOREIGN KEY(from_institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_handover_to_institution_id_institution FOREIGN KEY(to_institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_handover_transfer_id_learner_transfer FOREIGN KEY(transfer_id) REFERENCES acad.learner_transfer (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_handover_tenant_id_case_id ON sg.handover (tenant_id, case_id);

CREATE INDEX ix_handover_tenant_id_to_institution_id_status ON sg.handover (tenant_id, to_institution_id, status);
