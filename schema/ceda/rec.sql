-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS rec;

CREATE TABLE rec.digitisation_contract (
	contract_reference VARCHAR(60) NOT NULL, 
	contractor_name VARCHAR(200) NOT NULL, 
	rate_per_page INTEGER NOT NULL, 
	rate_per_document INTEGER NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	starts_on DATE NOT NULL, 
	ends_on DATE, 
	status VARCHAR(8) NOT NULL, 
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
	CONSTRAINT pk_digitisation_contract PRIMARY KEY (id), 
	CONSTRAINT uq_digitisation_contract_tenant_id_contract_reference UNIQUE (tenant_id, contract_reference), 
	CONSTRAINT uq_digitisation_contract_id_tenant_id UNIQUE (id, tenant_id), 
	CONSTRAINT ck_digitisation_contract_rates CHECK (rate_per_page >= 0 AND rate_per_document >= 0), 
	CONSTRAINT ck_digitisation_contract_dates CHECK (ends_on IS NULL OR ends_on >= starts_on), 
	CONSTRAINT ck_digitisation_contract_status CHECK (status IN ('active','closed'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE rec.integrity_sweep (
	after_version_id BINARY(16), 
	checked BIGINT NOT NULL, 
	failures INTEGER NOT NULL, 
	passes INTEGER NOT NULL, 
	last_run_at DATETIME(6), 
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
	CONSTRAINT pk_integrity_sweep PRIMARY KEY (id), 
	CONSTRAINT uq_integrity_sweep_tenant_id UNIQUE (tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE rec.archive_transfer (
	consignment_number VARCHAR(20) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	boxes INTEGER NOT NULL, 
	note VARCHAR(255), 
	approved_by BINARY(16), 
	approved_at DATETIME(6), 
	transfer_reference VARCHAR(60), 
	handed_over_on DATE, 
	handed_over_by BINARY(16), 
	received_by BINARY(16), 
	received_at DATETIME(6), 
	receipt_note VARCHAR(255), 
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
	CONSTRAINT pk_archive_transfer PRIMARY KEY (id), 
	CONSTRAINT uq_archive_transfer_tenant_id_consignment_number UNIQUE (tenant_id, consignment_number), 
	CONSTRAINT uq_archive_transfer_id_tenant_id UNIQUE (id, tenant_id), 
	CONSTRAINT ck_archive_transfer_status CHECK (status IN ('draft','approved','handed_over','received','cancelled')), 
	CONSTRAINT ck_archive_transfer_boxes CHECK (boxes >= 1), 
	CONSTRAINT fk_archive_transfer_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_archive_transfer_tenant_id_institution_id_status ON rec.archive_transfer (tenant_id, institution_id, status);

CREATE TABLE rec.digitisation_batch (
	institution_id BINARY(16) NOT NULL, 
	contract_id BINARY(16), 
	batch_number VARCHAR(20) NOT NULL, 
	operator_kind VARCHAR(10) NOT NULL, 
	contractor_name VARCHAR(200), 
	contract_reference VARCHAR(60), 
	operator_user_id BINARY(16) NOT NULL, 
	description VARCHAR(255) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	captured_at DATETIME(6), 
	qc_by BINARY(16), 
	qc_at DATETIME(6), 
	qc_sampled INTEGER, 
	qc_defects INTEGER, 
	qc_note VARCHAR(500), 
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
	CONSTRAINT pk_digitisation_batch PRIMARY KEY (id), 
	CONSTRAINT uq_digitisation_batch_tenant_id_batch_number UNIQUE (tenant_id, batch_number), 
	CONSTRAINT ck_digitisation_batch_operator_kind CHECK (operator_kind IN ('in_house','contractor')), 
	CONSTRAINT ck_digitisation_batch_status CHECK (status IN ('open','captured','accepted','rejected')), 
	CONSTRAINT ck_digitisation_batch_contractor CHECK (operator_kind = 'in_house' OR contractor_name IS NOT NULL), 
	CONSTRAINT uq_digitisation_batch_id_tenant_id UNIQUE (id, tenant_id), 
	CONSTRAINT fk_digitisation_batch_contract_id_digitisation_contract FOREIGN KEY(contract_id, tenant_id) REFERENCES rec.digitisation_contract (id, tenant_id), 
	CONSTRAINT fk_digitisation_batch_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_digitisation_batch_tenant_id_operator_user_id ON rec.digitisation_batch (tenant_id, operator_user_id);

CREATE TABLE rec.records_series (
	institution_id BINARY(16) NOT NULL, 
	plan VARCHAR(16) NOT NULL, 
	function_code VARCHAR(8) NOT NULL, 
	function_name VARCHAR(100) NOT NULL, 
	code VARCHAR(20) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	activity VARCHAR(200), 
	numbering VARCHAR(12) NOT NULL, 
	classification VARCHAR(12) NOT NULL, 
	paper_retain_years INTEGER, 
	paper_rule VARCHAR(20) NOT NULL, 
	vital BOOL NOT NULL, 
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
	CONSTRAINT pk_records_series PRIMARY KEY (id), 
	CONSTRAINT uq_records_series_tenant_id_institution_id_code UNIQUE (tenant_id, institution_id, code), 
	CONSTRAINT ck_records_series_numbering CHECK (numbering IN ('single','annual','self','alphabetical')), 
	CONSTRAINT ck_records_series_classification CHECK (classification IN ('public','internal','confidential','restricted','special')), 
	CONSTRAINT ck_records_series_paper_rule CHECK (paper_rule IN ('destroy','transfer_archives','retain')), 
	CONSTRAINT ck_records_series_years CHECK (paper_retain_years IS NULL OR paper_retain_years BETWEEN 0 AND 100), 
	CONSTRAINT fk_records_series_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE rec.billing_statement (
	statement_number VARCHAR(20) NOT NULL, 
	contract_id BINARY(16) NOT NULL, 
	batch_id BINARY(16) NOT NULL, 
	pages INTEGER NOT NULL, 
	documents INTEGER NOT NULL, 
	rate_per_page INTEGER NOT NULL, 
	rate_per_document INTEGER NOT NULL, 
	amount BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	status VARCHAR(8) NOT NULL, 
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
	CONSTRAINT pk_billing_statement PRIMARY KEY (id), 
	CONSTRAINT uq_billing_statement_tenant_id_statement_number UNIQUE (tenant_id, statement_number), 
	CONSTRAINT uq_billing_statement_tenant_id_batch_id UNIQUE (tenant_id, batch_id), 
	CONSTRAINT ck_billing_statement_status CHECK (status IN ('draft','approved','rejected')), 
	CONSTRAINT ck_billing_statement_amounts CHECK (pages >= 0 AND documents >= 0 AND amount >= 0), 
	CONSTRAINT fk_billing_statement_contract_id_digitisation_contract FOREIGN KEY(contract_id, tenant_id) REFERENCES rec.digitisation_contract (id, tenant_id), 
	CONSTRAINT fk_billing_statement_batch_id_digitisation_batch FOREIGN KEY(batch_id, tenant_id) REFERENCES rec.digitisation_batch (id, tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_billing_statement_tenant_id_contract_id_status ON rec.billing_statement (tenant_id, contract_id, status);

CREATE TABLE rec.capture_scan (
	batch_id BINARY(16) NOT NULL, 
	blob_key VARCHAR(200) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	mime VARCHAR(40) NOT NULL, 
	original_name VARCHAR(255), 
	pages INTEGER NOT NULL, 
	parts JSON NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	filed_at DATETIME(6), 
	filed_documents INTEGER, 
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
	CONSTRAINT pk_capture_scan PRIMARY KEY (id), 
	CONSTRAINT ck_capture_scan_status CHECK (status IN ('review','filed')), 
	CONSTRAINT ck_capture_scan_pages CHECK (pages >= 1), 
	CONSTRAINT uq_capture_scan_tenant_id_blob_key UNIQUE (tenant_id, blob_key), 
	CONSTRAINT fk_capture_scan_batch_id_digitisation_batch FOREIGN KEY(batch_id, tenant_id) REFERENCES rec.digitisation_batch (id, tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_capture_scan_tenant_id_batch_id_status ON rec.capture_scan (tenant_id, batch_id, status);

CREATE TABLE rec.paper_file (
	institution_id BINARY(16) NOT NULL, 
	series_id BINARY(16) NOT NULL, 
	file_number VARCHAR(40) NOT NULL, 
	seq INTEGER NOT NULL, 
	year INTEGER, 
	letter VARCHAR(1), 
	title VARCHAR(200) NOT NULL, 
	person_id BINARY(16), 
	classification VARCHAR(12) NOT NULL, 
	volume INTEGER NOT NULL, 
	previous_file_id BINARY(16), 
	opened_on DATE NOT NULL, 
	closed_on DATE, 
	status VARCHAR(12) NOT NULL, 
	home_location VARCHAR(120) NOT NULL, 
	holder_user_id BINARY(16), 
	holder_name VARCHAR(120), 
	out_since DATETIME(6), 
	due_back DATE, 
	digitised BOOL NOT NULL, 
	legal_hold BOOL NOT NULL, 
	keywords JSON NOT NULL, 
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
	CONSTRAINT pk_paper_file PRIMARY KEY (id), 
	CONSTRAINT uq_paper_file_tenant_id_institution_id_file_number_volume UNIQUE (tenant_id, institution_id, file_number, volume), 
	CONSTRAINT ck_paper_file_status CHECK (status IN ('open','closed','disposed','transferred')), 
	CONSTRAINT ck_paper_file_classification CHECK (classification IN ('public','internal','confidential','restricted','special')), 
	CONSTRAINT ck_paper_file_volume CHECK (volume >= 1), 
	CONSTRAINT ck_paper_file_dates CHECK (closed_on IS NULL OR closed_on >= opened_on), 
	CONSTRAINT uq_paper_file_id_tenant_id UNIQUE (id, tenant_id), 
	CONSTRAINT fk_paper_file_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_paper_file_series_id_records_series FOREIGN KEY(series_id) REFERENCES rec.records_series (id), 
	CONSTRAINT fk_paper_file_person_id_person FOREIGN KEY(person_id) REFERENCES mdm.person (id), 
	CONSTRAINT fk_paper_file_previous_file_id_paper_file FOREIGN KEY(previous_file_id) REFERENCES rec.paper_file (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_paper_file_tenant_id_person_id ON rec.paper_file (tenant_id, person_id);

CREATE INDEX ix_paper_file_tenant_id_series_id ON rec.paper_file (tenant_id, series_id);

CREATE INDEX ix_paper_file_tenant_id_status ON rec.paper_file (tenant_id, status);

CREATE TABLE rec.archive_transfer_item (
	transfer_id BINARY(16) NOT NULL, 
	file_id BINARY(16) NOT NULL, 
	box VARCHAR(20) NOT NULL, 
	documents INTEGER NOT NULL, 
	pages INTEGER NOT NULL, 
	batches JSON NOT NULL, 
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
	CONSTRAINT pk_archive_transfer_item PRIMARY KEY (id), 
	CONSTRAINT uq_archive_transfer_item_tenant_id_transfer_id_file_id UNIQUE (tenant_id, transfer_id, file_id), 
	CONSTRAINT fk_archive_transfer_item_transfer_id_archive_transfer FOREIGN KEY(transfer_id, tenant_id) REFERENCES rec.archive_transfer (id, tenant_id), 
	CONSTRAINT fk_archive_transfer_item_file_id_paper_file FOREIGN KEY(file_id, tenant_id) REFERENCES rec.paper_file (id, tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_archive_transfer_item_tenant_id_file_id ON rec.archive_transfer_item (tenant_id, file_id);

CREATE TABLE rec.document (
	document_number VARCHAR(30) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	series_id BINARY(16), 
	file_id BINARY(16), 
	folio INTEGER, 
	batch_id BINARY(16), 
	title VARCHAR(255) NOT NULL, 
	doc_type VARCHAR(20) NOT NULL, 
	classification VARCHAR(12) NOT NULL, 
	document_date DATE, 
	source VARCHAR(12) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	keywords JSON NOT NULL, 
	proposed JSON, 
	current_version INTEGER NOT NULL, 
	page_count INTEGER, 
	search_text MEDIUMTEXT NOT NULL, 
	search_revision INTEGER NOT NULL DEFAULT '0', 
	indexed_revision INTEGER NOT NULL DEFAULT '0', 
	captured_by BINARY(16), 
	indexed_by BINARY(16), 
	indexed_at DATETIME(6), 
	verified_by BINARY(16), 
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
	CONSTRAINT pk_document PRIMARY KEY (id), 
	CONSTRAINT uq_document_tenant_id_document_number UNIQUE (tenant_id, document_number), 
	CONSTRAINT ck_document_classification CHECK (classification IN ('public','internal','confidential','restricted','special')), 
	CONSTRAINT ck_document_status CHECK (status IN ('captured','indexed','verified')), 
	CONSTRAINT ck_document_source CHECK (source IN ('scanned','born_digital','email','upload')), 
	CONSTRAINT uq_document_id_tenant_id UNIQUE (id, tenant_id), 
	CONSTRAINT fk_document_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_document_series_id_records_series FOREIGN KEY(series_id) REFERENCES rec.records_series (id), 
	CONSTRAINT fk_document_file_id_paper_file FOREIGN KEY(file_id) REFERENCES rec.paper_file (id), 
	CONSTRAINT fk_document_batch_id_digitisation_batch FOREIGN KEY(batch_id) REFERENCES rec.digitisation_batch (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE FULLTEXT INDEX ft_document_search_text ON rec.document (search_text);

CREATE INDEX ix_document_tenant_id_batch_id ON rec.document (tenant_id, batch_id);

CREATE INDEX ix_document_tenant_id_file_id ON rec.document (tenant_id, file_id);

CREATE INDEX ix_document_tenant_id_institution_id_status ON rec.document (tenant_id, institution_id, status);

CREATE INDEX ix_document_tenant_id_search_revision ON rec.document (tenant_id, search_revision);

CREATE TABLE rec.file_movement (
	file_id BINARY(16) NOT NULL, 
	kind VARCHAR(14) NOT NULL, 
	to_user_id BINARY(16), 
	to_name VARCHAR(120), 
	moved_at DATETIME(6) NOT NULL, 
	due_back DATE, 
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
	CONSTRAINT pk_file_movement PRIMARY KEY (id), 
	CONSTRAINT ck_file_movement_kind CHECK (kind IN ('issue','return','pass','external_out','to_archives')), 
	CONSTRAINT fk_file_movement_file_id_paper_file FOREIGN KEY(file_id) REFERENCES rec.paper_file (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_file_movement_tenant_id_file_id ON rec.file_movement (tenant_id, file_id);

CREATE TABLE rec.paper_disposition (
	file_id BINARY(16) NOT NULL, 
	action VARCHAR(20) NOT NULL, 
	reason VARCHAR(255) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	requested_by BINARY(16), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(255), 
	certificate_reference VARCHAR(60), 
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
	CONSTRAINT pk_paper_disposition PRIMARY KEY (id), 
	CONSTRAINT ck_paper_disposition_action CHECK (action IN ('destroy','transfer_archives','retain')), 
	CONSTRAINT ck_paper_disposition_status CHECK (status IN ('pending','approved','rejected')), 
	CONSTRAINT fk_paper_disposition_file_id_paper_file FOREIGN KEY(file_id) REFERENCES rec.paper_file (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_paper_disposition_tenant_id_file_id ON rec.paper_disposition (tenant_id, file_id);

CREATE INDEX ix_paper_disposition_tenant_id_status ON rec.paper_disposition (tenant_id, status);

CREATE TABLE rec.document_access (
	document_id BINARY(16) NOT NULL, 
	user_id BINARY(16), 
	action VARCHAR(10) NOT NULL, 
	version INTEGER, 
	purpose VARCHAR(255), 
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
	CONSTRAINT pk_document_access PRIMARY KEY (id), 
	CONSTRAINT ck_document_access_action CHECK (action IN ('view','download','print','share')), 
	CONSTRAINT fk_document_access_document_id_document FOREIGN KEY(document_id) REFERENCES rec.document (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_document_access_tenant_id_document_id ON rec.document_access (tenant_id, document_id);

CREATE INDEX ix_document_access_tenant_id_user_id ON rec.document_access (tenant_id, user_id);

CREATE TABLE rec.document_link (
	document_id BINARY(16) NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	target_id BINARY(16) NOT NULL, 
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
	CONSTRAINT pk_document_link PRIMARY KEY (id), 
	CONSTRAINT uq_document_link_tenant_id_document_id_kind_target_id UNIQUE (tenant_id, document_id, kind, target_id), 
	CONSTRAINT ck_document_link_kind CHECK (kind IN ('learner','staff','person','institution','application')), 
	CONSTRAINT fk_document_link_document_id_document FOREIGN KEY(document_id) REFERENCES rec.document (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_document_link_tenant_id_kind_target_id ON rec.document_link (tenant_id, kind, target_id);

CREATE TABLE rec.document_version (
	document_id BINARY(16) NOT NULL, 
	version INTEGER NOT NULL, 
	blob_key VARCHAR(200) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	mime VARCHAR(40) NOT NULL, 
	original_name VARCHAR(255), 
	ocr_text MEDIUMTEXT, 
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
	CONSTRAINT pk_document_version PRIMARY KEY (id), 
	CONSTRAINT uq_document_version_tenant_id_document_id_version UNIQUE (tenant_id, document_id, version), 
	CONSTRAINT uq_document_version_tenant_id_blob_key UNIQUE (tenant_id, blob_key), 
	CONSTRAINT uq_document_version_id_tenant_id UNIQUE (id, tenant_id), 
	CONSTRAINT fk_document_version_document_id_document FOREIGN KEY(document_id) REFERENCES rec.document (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE rec.ocr_run (
	document_id BINARY(16) NOT NULL, 
	version INTEGER NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	engine VARCHAR(12) NOT NULL, 
	job_id VARCHAR(100), 
	attempts INTEGER NOT NULL, 
	next_attempt_at DATETIME(6) NOT NULL, 
	last_error VARCHAR(500), 
	text MEDIUMTEXT, 
	confidence FLOAT, 
	pages INTEGER, 
	finished_at DATETIME(6), 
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
	CONSTRAINT pk_ocr_run PRIMARY KEY (id), 
	CONSTRAINT ck_ocr_run_status CHECK (status IN ('queued','running','done','failed')), 
	CONSTRAINT ck_ocr_run_attempts CHECK (attempts >= 0), 
	CONSTRAINT ck_ocr_run_confidence CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 100), 
	CONSTRAINT fk_ocr_run_document_id_document FOREIGN KEY(document_id, tenant_id) REFERENCES rec.document (id, tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_ocr_run_status_next_attempt_at ON rec.ocr_run (status, next_attempt_at);

CREATE INDEX ix_ocr_run_tenant_id_document_id_version ON rec.ocr_run (tenant_id, document_id, version);

CREATE TABLE rec.share_link (
	document_id BINARY(16) NOT NULL, 
	version INTEGER NOT NULL, 
	token_hash VARCHAR(64) NOT NULL, 
	recipient VARCHAR(200) NOT NULL, 
	reason VARCHAR(255) NOT NULL, 
	expires_at DATETIME(6) NOT NULL, 
	revoked_at DATETIME(6), 
	revoked_by BINARY(16), 
	opened INTEGER NOT NULL, 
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
	CONSTRAINT pk_share_link PRIMARY KEY (id), 
	CONSTRAINT uq_share_link_token_hash UNIQUE (token_hash), 
	CONSTRAINT uq_share_link_id_tenant_id UNIQUE (id, tenant_id), 
	CONSTRAINT fk_share_link_document_id_document FOREIGN KEY(document_id, tenant_id) REFERENCES rec.document (id, tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_share_link_tenant_id_document_id ON rec.share_link (tenant_id, document_id);

CREATE TABLE rec.integrity_incident (
	version_id BINARY(16) NOT NULL, 
	document_id BINARY(16) NOT NULL, 
	kind VARCHAR(8) NOT NULL, 
	expected_sha256 VARCHAR(64) NOT NULL, 
	actual_sha256 VARCHAR(64), 
	detected_at DATETIME(6) NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	resolved_by BINARY(16), 
	resolved_at DATETIME(6), 
	resolution VARCHAR(255), 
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
	CONSTRAINT pk_integrity_incident PRIMARY KEY (id), 
	CONSTRAINT ck_integrity_incident_kind CHECK (kind IN ('mismatch','missing')), 
	CONSTRAINT ck_integrity_incident_status CHECK (status IN ('open','resolved')), 
	CONSTRAINT fk_integrity_incident_version_id_document_version FOREIGN KEY(version_id, tenant_id) REFERENCES rec.document_version (id, tenant_id), 
	CONSTRAINT fk_integrity_incident_document_id_document FOREIGN KEY(document_id, tenant_id) REFERENCES rec.document (id, tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_integrity_incident_tenant_id_status ON rec.integrity_incident (tenant_id, status);

CREATE TABLE rec.record_disclosure (
	share_link_id BINARY(16) NOT NULL, 
	document_id BINARY(16) NOT NULL, 
	action VARCHAR(8) NOT NULL, 
	recipient VARCHAR(200) NOT NULL, 
	user_id BINARY(16), 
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
	CONSTRAINT pk_record_disclosure PRIMARY KEY (id), 
	CONSTRAINT ck_record_disclosure_action CHECK (action IN ('created','opened','revoked')), 
	CONSTRAINT fk_record_disclosure_share_link_id_share_link FOREIGN KEY(share_link_id, tenant_id) REFERENCES rec.share_link (id, tenant_id), 
	CONSTRAINT fk_record_disclosure_document_id_document FOREIGN KEY(document_id, tenant_id) REFERENCES rec.document (id, tenant_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_record_disclosure_tenant_id_document_id ON rec.record_disclosure (tenant_id, document_id);
