-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS well;

CREATE TABLE well.intervention (
	institution_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	area VARCHAR(10) NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	plan VARCHAR(2000) NOT NULL, 
	owner_id BINARY(16) NOT NULL, 
	measure VARCHAR(16) NOT NULL, 
	baseline NUMERIC(6, 3), 
	target NUMERIC(6, 3), 
	started_on DATE NOT NULL, 
	review_due DATE NOT NULL, 
	status VARCHAR(6) NOT NULL, 
	closed_on DATE, 
	closed_by BINARY(16), 
	outcome VARCHAR(10), 
	outcome_value NUMERIC(6, 3), 
	outcome_note VARCHAR(1000), 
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
	CONSTRAINT pk_intervention PRIMARY KEY (id), 
	CONSTRAINT ck_intervention_area CHECK (area IN ('attendance','behaviour','wellbeing','learning','other')), 
	CONSTRAINT ck_intervention_measure CHECK (measure IN ('attendance_rate','negative_points','wellbeing_mood','none')), 
	CONSTRAINT ck_intervention_status CHECK (status IN ('open','closed')), 
	CONSTRAINT ck_intervention_outcome CHECK (outcome IS NULL OR outcome IN ('met','partly_met','not_met','stopped')), 
	CONSTRAINT ck_intervention_closed CHECK (status <> 'closed' OR (closed_on IS NOT NULL AND outcome IS NOT NULL)), 
	CONSTRAINT fk_intervention_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_intervention_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_intervention_tenant_id_institution_id_status_review_due ON well.intervention (tenant_id, institution_id, status, review_due);

CREATE INDEX ix_intervention_tenant_id_learner_id ON well.intervention (tenant_id, learner_id);

CREATE TABLE well.wellbeing_check (
	institution_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	checked_on DATE NOT NULL, 
	checked_at DATETIME(6) NOT NULL, 
	given_by VARCHAR(7) NOT NULL, 
	recorded_by BINARY(16), 
	mood INTEGER NOT NULL, 
	wants_to_talk BOOL NOT NULL, 
	note VARCHAR(500), 
	flagged BOOL NOT NULL, 
	followed_up_by BINARY(16), 
	followed_up_at DATETIME(6), 
	follow_up_note VARCHAR(500), 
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
	CONSTRAINT pk_wellbeing_check PRIMARY KEY (id), 
	CONSTRAINT ck_wellbeing_check_mood CHECK (mood BETWEEN 1 AND 5), 
	CONSTRAINT ck_wellbeing_check_given_by CHECK (given_by IN ('learner','staff')), 
	CONSTRAINT ck_wellbeing_check_follow_up_note CHECK (followed_up_at IS NULL OR follow_up_note IS NOT NULL), 
	CONSTRAINT fk_wellbeing_check_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_wellbeing_check_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_wellbeing_check_tenant_id_institution_id_flagged_foll_ffd8 ON well.wellbeing_check (tenant_id, institution_id, flagged, followed_up_at);

CREATE INDEX ix_wellbeing_check_tenant_id_learner_id_checked_on ON well.wellbeing_check (tenant_id, learner_id, checked_on);

CREATE TABLE well.intervention_note (
	intervention_id BINARY(16) NOT NULL, 
	kind VARCHAR(7) NOT NULL, 
	on_date DATE NOT NULL, 
	text VARCHAR(2000) NOT NULL, 
	value NUMERIC(6, 3), 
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
	CONSTRAINT pk_intervention_note PRIMARY KEY (id), 
	CONSTRAINT ck_intervention_note_kind CHECK (kind IN ('session','review','note')), 
	CONSTRAINT fk_intervention_note_intervention_id_intervention FOREIGN KEY(intervention_id) REFERENCES well.intervention (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_intervention_note_tenant_id_intervention_id_on_date ON well.intervention_note (tenant_id, intervention_id, on_date);

CREATE TABLE well.behaviour_event (
	institution_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	class_group_id BINARY(16), 
	kind VARCHAR(8) NOT NULL, 
	category VARCHAR(12) NOT NULL, 
	points INTEGER NOT NULL, 
	note VARCHAR(500), 
	occurred_at DATETIME(6) NOT NULL, 
	recorded_by BINARY(16), 
	withdrawn_at DATETIME(6), 
	withdrawn_by BINARY(16), 
	withdrawn_reason VARCHAR(500), 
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
	CONSTRAINT pk_behaviour_event PRIMARY KEY (id), 
	CONSTRAINT ck_behaviour_event_kind CHECK (kind IN ('positive','negative')), 
	CONSTRAINT ck_behaviour_event_category CHECK (category IN ('effort','achievement','kindness','leadership','community','other','lateness','disruption','homework','uniform','unkindness','damage','defiance')), 
	CONSTRAINT ck_behaviour_event_points CHECK (points BETWEEN 1 AND 5), 
	CONSTRAINT ck_behaviour_event_withdrawn_reason CHECK (withdrawn_at IS NULL OR withdrawn_reason IS NOT NULL), 
	CONSTRAINT fk_behaviour_event_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_behaviour_event_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_behaviour_event_class_group_id_class_group FOREIGN KEY(class_group_id) REFERENCES acad.class_group (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_behaviour_event_tenant_id_institution_id_occurred_at ON well.behaviour_event (tenant_id, institution_id, occurred_at);

CREATE INDEX ix_behaviour_event_tenant_id_learner_id_occurred_at ON well.behaviour_event (tenant_id, learner_id, occurred_at);

CREATE TABLE well.behaviour_sanction (
	institution_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	event_id BINARY(16), 
	kind VARCHAR(18) NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	on_date DATE NOT NULL, 
	minutes INTEGER, 
	days INTEGER, 
	status VARCHAR(9) NOT NULL, 
	decided_by BINARY(16), 
	decided_at DATETIME(6) NOT NULL, 
	parents_told_at DATETIME(6), 
	closed_by BINARY(16), 
	closed_at DATETIME(6), 
	closing_note VARCHAR(500), 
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
	CONSTRAINT pk_behaviour_sanction PRIMARY KEY (id), 
	CONSTRAINT ck_behaviour_sanction_kind CHECK (kind IN ('warning','detention','internal_exclusion','suspension')), 
	CONSTRAINT ck_behaviour_sanction_status CHECK (status IN ('set','served','missed','cancelled')), 
	CONSTRAINT ck_behaviour_sanction_suspension_days CHECK (kind <> 'suspension' OR days IS NOT NULL), 
	CONSTRAINT ck_behaviour_sanction_detention_minutes CHECK (kind <> 'detention' OR minutes IS NOT NULL), 
	CONSTRAINT fk_behaviour_sanction_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_behaviour_sanction_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_behaviour_sanction_event_id_behaviour_event FOREIGN KEY(event_id) REFERENCES well.behaviour_event (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_behaviour_sanction_tenant_id_institution_id_status_on_date ON well.behaviour_sanction (tenant_id, institution_id, status, on_date);

CREATE INDEX ix_behaviour_sanction_tenant_id_learner_id_on_date ON well.behaviour_sanction (tenant_id, learner_id, on_date);
