-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS msg;

CREATE TABLE msg.notification (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	category VARCHAR(14) NOT NULL, 
	emergency BOOL NOT NULL, 
	title VARCHAR(140) NOT NULL, 
	body VARCHAR(500) NOT NULL, 
	link VARCHAR(200), 
	source_type VARCHAR(24), 
	source_id BINARY(16), 
	created_at DATETIME(6) NOT NULL, 
	read_at DATETIME(6), 
	CONSTRAINT pk_notification PRIMARY KEY (id), 
	CONSTRAINT ck_notification_category CHECK (category IN ('message','announcement','emergency','fees','attendance','results','behaviour','send','system','photos')), 
	CONSTRAINT fk_notification_user_id_app_user FOREIGN KEY(user_id) REFERENCES iam.app_user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_notification_tenant_id_source_type_source_id ON msg.notification (tenant_id, source_type, source_id);

CREATE INDEX ix_notification_tenant_id_user_id_created_at ON msg.notification (tenant_id, user_id, created_at);

CREATE TABLE msg.notification_preference (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	quiet_start INTEGER, 
	quiet_end INTEGER, 
	email_digest BOOL NOT NULL, 
	channels JSON NOT NULL, 
	updated_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_notification_preference PRIMARY KEY (id), 
	CONSTRAINT uq_notification_preference_tenant_id_user_id UNIQUE (tenant_id, user_id), 
	CONSTRAINT fk_notification_preference_user_id_app_user FOREIGN KEY(user_id) REFERENCES iam.app_user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE msg.push_subscription (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	endpoint VARCHAR(1000) NOT NULL, 
	endpoint_hash VARCHAR(64) NOT NULL, 
	p256dh VARCHAR(100) NOT NULL, 
	auth VARCHAR(32) NOT NULL, 
	label VARCHAR(80), 
	created_at DATETIME(6) NOT NULL, 
	last_used_at DATETIME(6), 
	revoked_at DATETIME(6), 
	CONSTRAINT pk_push_subscription PRIMARY KEY (id), 
	CONSTRAINT uq_push_subscription_tenant_id_endpoint_hash UNIQUE (tenant_id, endpoint_hash), 
	CONSTRAINT fk_push_subscription_user_id_app_user FOREIGN KEY(user_id) REFERENCES iam.app_user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_push_subscription_tenant_id_user_id ON msg.push_subscription (tenant_id, user_id);

CREATE TABLE msg.daybook_template (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	priority VARCHAR(6) NOT NULL, 
	subject VARCHAR(200) NOT NULL, 
	body VARCHAR(4000), 
	needs_acceptance BOOL NOT NULL, 
	learner_id BINARY(16), 
	assignees TEXT NOT NULL, 
	group_code VARCHAR(20), 
	due_in_days INTEGER, 
	repeat_days INTEGER, 
	next_on DATE, 
	active BOOL NOT NULL, 
	created_by BINARY(16), 
	created_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_daybook_template PRIMARY KEY (id), 
	CONSTRAINT ck_daybook_template_kind CHECK (kind IN ('learner','personal','announcement')), 
	CONSTRAINT ck_daybook_template_priority CHECK (priority IN ('low','normal','high','urgent')), 
	CONSTRAINT ck_daybook_template_repeat CHECK (repeat_days IS NULL OR repeat_days BETWEEN 1 AND 366), 
	CONSTRAINT fk_daybook_template_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_daybook_template_active_next_on ON msg.daybook_template (active, next_on);

CREATE INDEX ix_daybook_template_tenant_id_scope_node_id_active ON msg.daybook_template (tenant_id, scope_node_id, active);

CREATE TABLE msg.notification_delivery (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	notification_id BINARY(16) NOT NULL, 
	channel VARCHAR(7) NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	due_at DATETIME(6) NOT NULL, 
	digest BOOL NOT NULL, 
	attempts INTEGER NOT NULL, 
	sent_at DATETIME(6), 
	detail VARCHAR(200), 
	CONSTRAINT pk_notification_delivery PRIMARY KEY (id), 
	CONSTRAINT uq_notification_delivery_notification_id_channel UNIQUE (notification_id, channel), 
	CONSTRAINT ck_notification_delivery_channel CHECK (channel IN ('in_app','email','sms','push')), 
	CONSTRAINT ck_notification_delivery_status CHECK (status IN ('pending','sent','failed','skipped')), 
	CONSTRAINT fk_notification_delivery_notification_id_notification FOREIGN KEY(notification_id) REFERENCES msg.notification (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_notification_delivery_status_due_at ON msg.notification_delivery (status, due_at);

CREATE TABLE msg.daybook_task (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	priority VARCHAR(6) NOT NULL, 
	subject VARCHAR(200) NOT NULL, 
	body VARCHAR(4000), 
	due_on DATE, 
	remind_on DATE, 
	needs_acceptance BOOL NOT NULL, 
	learner_id BINARY(16), 
	history TEXT, 
	group_label VARCHAR(60), 
	template_id BINARY(16), 
	about_task_id BINARY(16), 
	status VARCHAR(10) NOT NULL, 
	created_by BINARY(16), 
	created_at DATETIME(6) NOT NULL, 
	closed_by BINARY(16), 
	closed_at DATETIME(6), 
	CONSTRAINT pk_daybook_task PRIMARY KEY (id), 
	CONSTRAINT ck_daybook_task_kind CHECK (kind IN ('learner','personal','announcement','notification')), 
	CONSTRAINT ck_daybook_task_priority CHECK (priority IN ('low','normal','high','urgent')), 
	CONSTRAINT ck_daybook_task_status CHECK (status IN ('open','done','cancelled')), 
	CONSTRAINT ck_daybook_task_learner CHECK (kind <> 'learner' OR learner_id IS NOT NULL), 
	CONSTRAINT fk_daybook_task_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_daybook_task_template_id_daybook_template FOREIGN KEY(template_id) REFERENCES msg.daybook_template (id), 
	CONSTRAINT fk_daybook_task_about_task_id_daybook_task FOREIGN KEY(about_task_id) REFERENCES msg.daybook_task (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_daybook_task_tenant_id_created_by_status ON msg.daybook_task (tenant_id, created_by, status);

CREATE INDEX ix_daybook_task_tenant_id_scope_node_id_status ON msg.daybook_task (tenant_id, scope_node_id, status);

CREATE TABLE msg.conversation (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	title VARCHAR(120), 
	comm_class VARCHAR(14) NOT NULL, 
	posting VARCHAR(6) NOT NULL, 
	institution_id BINARY(16), 
	class_group_id BINARY(16), 
	year_code VARCHAR(8), 
	department VARCHAR(100), 
	direct_key VARCHAR(73), 
	next_seq INTEGER NOT NULL, 
	last_message_at DATETIME(6), 
	created_by BINARY(16), 
	created_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_conversation PRIMARY KEY (id), 
	CONSTRAINT uq_conversation_tenant_id_direct_key UNIQUE (tenant_id, direct_key), 
	CONSTRAINT ck_conversation_kind CHECK (kind IN ('direct','group','class','staff','authority','announcement','year_group','department')), 
	CONSTRAINT ck_conversation_comm_class CHECK (comm_class IN ('institutional','protected')), 
	CONSTRAINT ck_conversation_posting CHECK (posting IN ('all','admins')), 
	CONSTRAINT fk_conversation_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_conversation_class_group_id_class_group FOREIGN KEY(class_group_id) REFERENCES acad.class_group (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_conversation_tenant_id_last_message_at ON msg.conversation (tenant_id, last_message_at);

CREATE TABLE msg.daybook_assignee (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	task_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	note VARCHAR(500), 
	updated_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_daybook_assignee PRIMARY KEY (id), 
	CONSTRAINT uq_daybook_assignee_task_id_user_id UNIQUE (task_id, user_id), 
	CONSTRAINT ck_daybook_assignee_status CHECK (status IN ('new','accepted','declined','done')), 
	CONSTRAINT fk_daybook_assignee_task_id_daybook_task FOREIGN KEY(task_id) REFERENCES msg.daybook_task (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_daybook_assignee_tenant_id_user_id_status ON msg.daybook_assignee (tenant_id, user_id, status);

CREATE TABLE msg.daybook_event (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	task_id BINARY(16) NOT NULL, 
	action VARCHAR(12) NOT NULL, 
	note VARCHAR(500), 
	by_user BINARY(16), 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_daybook_event PRIMARY KEY (id), 
	CONSTRAINT fk_daybook_event_task_id_daybook_task FOREIGN KEY(task_id) REFERENCES msg.daybook_task (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_daybook_event_tenant_id_task_id ON msg.daybook_event (tenant_id, task_id);

CREATE TABLE msg.broadcast (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	institution_id BINARY(16), 
	audience VARCHAR(8) NOT NULL, 
	title VARCHAR(120) NOT NULL, 
	body_enc MEDIUMBLOB NOT NULL, 
	emergency BOOL NOT NULL, 
	scheduled_at DATETIME(6), 
	status VARCHAR(10) NOT NULL, 
	created_by BINARY(16) NOT NULL, 
	created_at DATETIME(6) NOT NULL, 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(500), 
	sent_at DATETIME(6), 
	conversation_id BINARY(16), 
	recipients INTEGER, 
	CONSTRAINT pk_broadcast PRIMARY KEY (id), 
	CONSTRAINT ck_broadcast_audience CHECK (audience IN ('staff','parents','everyone')), 
	CONSTRAINT ck_broadcast_status CHECK (status IN ('submitted','approved','returned','sent','cancelled')), 
	CONSTRAINT fk_broadcast_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_broadcast_conversation_id_conversation FOREIGN KEY(conversation_id) REFERENCES msg.conversation (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_broadcast_status_scheduled_at ON msg.broadcast (status, scheduled_at);

CREATE INDEX ix_broadcast_tenant_id_scope_node_id_created_at ON msg.broadcast (tenant_id, scope_node_id, created_at);

CREATE TABLE msg.conversation_access (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	conversation_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	purpose VARCHAR(255) NOT NULL, 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_conversation_access PRIMARY KEY (id), 
	CONSTRAINT fk_conversation_access_conversation_id_conversation FOREIGN KEY(conversation_id) REFERENCES msg.conversation (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_conversation_access_tenant_id_conversation_id ON msg.conversation_access (tenant_id, conversation_id);

CREATE TABLE msg.conversation_member (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	conversation_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	`role` VARCHAR(10) NOT NULL, 
	derived BOOL NOT NULL, 
	joined_at DATETIME(6) NOT NULL, 
	left_at DATETIME(6), 
	last_read_seq INTEGER NOT NULL, 
	muted BOOL NOT NULL, 
	CONSTRAINT pk_conversation_member PRIMARY KEY (id), 
	CONSTRAINT uq_conversation_member_tenant_id_conversation_id_user_id UNIQUE (tenant_id, conversation_id, user_id), 
	CONSTRAINT ck_conversation_member_role CHECK (role IN ('owner','admin','member','read_only')), 
	CONSTRAINT fk_conversation_member_conversation_id_conversation FOREIGN KEY(conversation_id) REFERENCES msg.conversation (id), 
	CONSTRAINT fk_conversation_member_user_id_app_user FOREIGN KEY(user_id) REFERENCES iam.app_user (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_conversation_member_tenant_id_user_id ON msg.conversation_member (tenant_id, user_id);

CREATE TABLE msg.message (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	conversation_id BINARY(16) NOT NULL, 
	seq INTEGER NOT NULL, 
	sender_user_id BINARY(16), 
	sent_at DATETIME(6) NOT NULL, 
	kind VARCHAR(6) NOT NULL, 
	body_enc MEDIUMBLOB, 
	reply_to_id BINARY(16), 
	edited_at DATETIME(6), 
	deleted_at DATETIME(6), 
	deleted_by BINARY(16), 
	CONSTRAINT pk_message PRIMARY KEY (id), 
	CONSTRAINT uq_message_tenant_id_conversation_id_seq UNIQUE (tenant_id, conversation_id, seq), 
	CONSTRAINT ck_message_kind CHECK (kind IN ('text','file','system')), 
	CONSTRAINT fk_message_conversation_id_conversation FOREIGN KEY(conversation_id) REFERENCES msg.conversation (id), 
	CONSTRAINT fk_message_reply_to_id_message FOREIGN KEY(reply_to_id) REFERENCES msg.message (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE msg.message_attachment (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	message_id BINARY(16) NOT NULL, 
	blob_key VARCHAR(200) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	mime VARCHAR(100) NOT NULL, 
	name_enc BLOB(1024) NOT NULL, 
	scan_status VARCHAR(12) NOT NULL, 
	scan_signature VARCHAR(120), 
	scanned_at DATETIME(6), 
	CONSTRAINT pk_message_attachment PRIMARY KEY (id), 
	CONSTRAINT uq_message_attachment_tenant_id_blob_key UNIQUE (tenant_id, blob_key), 
	CONSTRAINT ck_message_attachment_scan_status CHECK (scan_status IN ('not_scanned','pending','clean','infected')), 
	CONSTRAINT fk_message_attachment_message_id_message FOREIGN KEY(message_id) REFERENCES msg.message (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_message_attachment_scan_status ON msg.message_attachment (scan_status);

CREATE INDEX ix_message_attachment_tenant_id_message_id ON msg.message_attachment (tenant_id, message_id);

CREATE TABLE msg.message_edit (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	message_id BINARY(16) NOT NULL, 
	body_enc MEDIUMBLOB NOT NULL, 
	edited_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_message_edit PRIMARY KEY (id), 
	CONSTRAINT fk_message_edit_message_id_message FOREIGN KEY(message_id) REFERENCES msg.message (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_message_edit_tenant_id_message_id ON msg.message_edit (tenant_id, message_id);

CREATE TABLE msg.message_reaction (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	message_id BINARY(16) NOT NULL, 
	user_id BINARY(16) NOT NULL, 
	emoji VARCHAR(8) NOT NULL, 
	CONSTRAINT pk_message_reaction PRIMARY KEY (id), 
	CONSTRAINT uq_message_reaction_tenant_id_message_id_user_id_emoji UNIQUE (tenant_id, message_id, user_id, emoji), 
	CONSTRAINT fk_message_reaction_message_id_message FOREIGN KEY(message_id) REFERENCES msg.message (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE msg.message_report (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	message_id BINARY(16) NOT NULL, 
	reporter_user_id BINARY(16) NOT NULL, 
	reason VARCHAR(500) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	handled_by BINARY(16), 
	handled_at DATETIME(6), 
	note VARCHAR(500), 
	created_at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_message_report PRIMARY KEY (id), 
	CONSTRAINT ck_message_report_status CHECK (status IN ('open','dismissed','actioned')), 
	CONSTRAINT fk_message_report_message_id_message FOREIGN KEY(message_id) REFERENCES msg.message (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_message_report_tenant_id_status ON msg.message_report (tenant_id, status);
