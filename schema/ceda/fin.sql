-- Generated from the Python domain model by scripts/generate_ddl.py. Do not edit.
CREATE DATABASE IF NOT EXISTS fin;

CREATE TABLE fin.army_concession_rule (
	name VARCHAR(120) NOT NULL, 
	basis VARCHAR(18) NOT NULL, 
	percent_bp INTEGER, 
	amount_minor BIGINT, 
	charges JSON, 
	status VARCHAR(8) NOT NULL, 
	verification VARCHAR(12) NOT NULL, 
	proposed_by BINARY(16), 
	approved_by BINARY(16), 
	approved_at DATETIME(6), 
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
	CONSTRAINT pk_army_concession_rule PRIMARY KEY (id), 
	CONSTRAINT ck_army_concession_rule_basis CHECK (basis IN ('serving', 'retired', 'deceased', 'discharged', 'killed_in_service')), 
	CONSTRAINT ck_army_concession_rule_status CHECK (status IN ('proposed', 'active', 'retired')), 
	CONSTRAINT ck_army_concession_rule_percent_or_amount CHECK ((percent_bp IS NULL) <> (amount_minor IS NULL)), 
	CONSTRAINT ck_army_concession_rule_verification CHECK (verification IN ('confirmed', 'to_confirm'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE fin.discount_rule (
	kind VARCHAR(12) NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	percent_bp INTEGER NOT NULL, 
	charges JSON, 
	min_child INTEGER NOT NULL, 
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
	CONSTRAINT pk_discount_rule PRIMARY KEY (id), 
	CONSTRAINT ck_discount_rule_kind CHECK (kind IN ('sibling','staff_child')), 
	CONSTRAINT ck_discount_rule_percent CHECK (percent_bp BETWEEN 1 AND 10000), 
	CONSTRAINT ck_discount_rule_status CHECK (status IN ('active','ended'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE fin.fee_rule (
	charge_code VARCHAR(20) NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	period VARCHAR(8) NOT NULL, 
	priority INTEGER NOT NULL, 
	levels JSON, 
	years JSON, 
	institution_types JSON, 
	ownership VARCHAR(8), 
	status VARCHAR(10) NOT NULL, 
	version INTEGER NOT NULL, 
	supersedes_id BINARY(16), 
	effective_from DATE NOT NULL, 
	effective_to DATE, 
	published_by BINARY(16), 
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
	CONSTRAINT pk_fee_rule PRIMARY KEY (id), 
	CONSTRAINT ck_fee_rule_status CHECK (status IN ('draft','published','retired')), 
	CONSTRAINT ck_fee_rule_period CHECK (period IN ('term','session')), 
	CONSTRAINT ck_fee_rule_ownership CHECK (ownership IS NULL OR ownership IN ('public','private')), 
	CONSTRAINT ck_fee_rule_amount CHECK (amount_minor >= 0), 
	CONSTRAINT fk_fee_rule_supersedes_id_fee_rule FOREIGN KEY(supersedes_id) REFERENCES fin.fee_rule (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_fee_rule_tenant_id_charge_code_status ON fin.fee_rule (tenant_id, charge_code, status);

CREATE TABLE fin.ledger_entry (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	scope_node_id BINARY(16) NOT NULL, 
	journal_id BINARY(16) NOT NULL, 
	account VARCHAR(40) NOT NULL, 
	debit_minor BIGINT NOT NULL, 
	credit_minor BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	memo VARCHAR(120) NOT NULL, 
	invoice_id BINARY(16), 
	payment_id BINARY(16), 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_ledger_entry PRIMARY KEY (id), 
	CONSTRAINT ck_ledger_entry_one_side CHECK ((debit_minor > 0 AND credit_minor = 0) OR (credit_minor > 0 AND debit_minor = 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_ledger_entry_tenant_id_journal_id ON fin.ledger_entry (tenant_id, journal_id);

CREATE INDEX ix_ledger_entry_tenant_id_scope_node_id_account ON fin.ledger_entry (tenant_id, scope_node_id, account);

CREATE TABLE fin.payment_account (
	gateway VARCHAR(12) NOT NULL, 
	secret_enc VARBINARY(512), 
	secret_hint VARCHAR(8), 
	webhook_key VARCHAR(40) NOT NULL, 
	channels JSON NOT NULL, 
	bank_name VARCHAR(80), 
	account_name VARCHAR(120), 
	account_number VARCHAR(10), 
	instructions VARCHAR(500), 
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
	CONSTRAINT pk_payment_account PRIMARY KEY (id), 
	CONSTRAINT uq_payment_account_tenant_id_scope_node_id UNIQUE (tenant_id, scope_node_id), 
	CONSTRAINT uq_payment_account_webhook_key UNIQUE (webhook_key), 
	CONSTRAINT ck_payment_account_gateway CHECK (gateway IN ('paystack'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE fin.payment_account_change (
	channels JSON NOT NULL, 
	secret_enc VARBINARY(512), 
	secret_hint VARCHAR(8), 
	bank_name VARCHAR(80), 
	account_name VARCHAR(120), 
	account_number VARCHAR(10), 
	instructions VARCHAR(500), 
	status VARCHAR(10) NOT NULL, 
	requested_by BINARY(16), 
	requested_at DATETIME(6) NOT NULL, 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(300), 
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
	CONSTRAINT pk_payment_account_change PRIMARY KEY (id), 
	CONSTRAINT ck_payment_account_change_status CHECK (status IN ('pending','approved','rejected'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_payment_account_change_tenant_id_scope_node_id_status ON fin.payment_account_change (tenant_id, scope_node_id, status);

CREATE TABLE fin.remittance (
	period_name VARCHAR(60) NOT NULL, 
	snapshot JSON NOT NULL, 
	enrolled INTEGER NOT NULL, 
	charged_minor BIGINT NOT NULL, 
	collected_minor BIGINT NOT NULL, 
	due_minor BIGINT NOT NULL, 
	remitted_minor BIGINT NOT NULL, 
	remittance_ref VARCHAR(64), 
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
	CONSTRAINT pk_remittance PRIMARY KEY (id), 
	CONSTRAINT uq_remittance_tenant_id_scope_node_id_period_name UNIQUE (tenant_id, scope_node_id, period_name), 
	CONSTRAINT ck_remittance_status CHECK (status IN ('reconciled','remitted'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE fin.access_fee_schedule (
	institution_type VARCHAR(24) NOT NULL, 
	ownership VARCHAR(8) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	operator_share_bp INTEGER NOT NULL, 
	valid_from DATE NOT NULL, 
	fee_rule_id BINARY(16), 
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
	CONSTRAINT pk_access_fee_schedule PRIMARY KEY (id), 
	CONSTRAINT uq_access_fee_schedule_tenant_id_scope_node_id_instituti_6105 UNIQUE (tenant_id, scope_node_id, institution_type, ownership, valid_from), 
	CONSTRAINT ck_access_fee_schedule_ownership CHECK (ownership IN ('public','private')), 
	CONSTRAINT fk_access_fee_schedule_fee_rule_id_fee_rule FOREIGN KEY(fee_rule_id) REFERENCES fin.fee_rule (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE fin.bank_reconciliation (
	institution_id BINARY(16) NOT NULL, 
	month VARCHAR(7) NOT NULL, 
	statement_minor BIGINT NOT NULL, 
	book_minor BIGINT NOT NULL, 
	income_minor BIGINT NOT NULL, 
	spent_minor BIGINT NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	note VARCHAR(500), 
	reconciled_by BINARY(16), 
	reconciled_at DATETIME(6) NOT NULL, 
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
	CONSTRAINT pk_bank_reconciliation PRIMARY KEY (id), 
	CONSTRAINT ck_bank_reconciliation_status CHECK (status IN ('reconciled','difference')), 
	CONSTRAINT fk_bank_reconciliation_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_bank_reconciliation_tenant_id_institution_id_month ON fin.bank_reconciliation (tenant_id, institution_id, month);

CREATE TABLE fin.billing_run (
	institution_id BINARY(16) NOT NULL, 
	period_id BINARY(16) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	due_on DATE NOT NULL, 
	prepared_by BINARY(16), 
	approved_by BINARY(16), 
	approved_at DATETIME(6), 
	issued_at DATETIME(6), 
	totals JSON NOT NULL, 
	exceptions JSON NOT NULL, 
	preview JSON NOT NULL, 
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
	CONSTRAINT pk_billing_run PRIMARY KEY (id), 
	CONSTRAINT ck_billing_run_status CHECK (status IN ('preview','approved','issued','cancelled')), 
	CONSTRAINT fk_billing_run_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_billing_run_period_id_academic_period FOREIGN KEY(period_id) REFERENCES acad.academic_period (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_billing_run_tenant_id_institution_id_period_id ON fin.billing_run (tenant_id, institution_id, period_id);

CREATE TABLE fin.expense (
	number VARCHAR(20) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	spent_on DATE NOT NULL, 
	category VARCHAR(24) NOT NULL, 
	payee VARCHAR(120) NOT NULL, 
	description VARCHAR(500) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	method VARCHAR(14) NOT NULL, 
	reference VARCHAR(60), 
	status VARCHAR(10) NOT NULL, 
	recorded_by BINARY(16), 
	recorded_at DATETIME(6) NOT NULL, 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(300), 
	journal_id BINARY(16), 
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
	CONSTRAINT pk_expense PRIMARY KEY (id), 
	CONSTRAINT uq_expense_tenant_id_number UNIQUE (tenant_id, number), 
	CONSTRAINT ck_expense_status CHECK (status IN ('pending','approved','rejected')), 
	CONSTRAINT ck_expense_method CHECK (method IN ('bank_transfer','cash','cheque','pos')), 
	CONSTRAINT ck_expense_amount CHECK (amount_minor > 0), 
	CONSTRAINT fk_expense_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_expense_tenant_id_institution_id_spent_on ON fin.expense (tenant_id, institution_id, spent_on);

CREATE INDEX ix_expense_tenant_id_institution_id_status ON fin.expense (tenant_id, institution_id, status);

CREATE TABLE fin.funding_award (
	learner_id BINARY(16) NOT NULL, 
	source VARCHAR(12) NOT NULL, 
	funder VARCHAR(120) NOT NULL, 
	percent_bp INTEGER, 
	amount_minor BIGINT, 
	charges JSON, 
	starts_on DATE NOT NULL, 
	ends_on DATE, 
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
	CONSTRAINT pk_funding_award PRIMARY KEY (id), 
	CONSTRAINT ck_funding_award_source CHECK (source IN ('government','scholarship','sponsor','employer')), 
	CONSTRAINT ck_funding_award_percent_or_amount CHECK ((percent_bp IS NULL) <> (amount_minor IS NULL)), 
	CONSTRAINT ck_funding_award_status CHECK (status IN ('active','ended')), 
	CONSTRAINT fk_funding_award_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_funding_award_tenant_id_learner_id ON fin.funding_award (tenant_id, learner_id);

CREATE TABLE fin.army_concession (
	ward_id BINARY(16) NOT NULL, 
	rule_id BINARY(16) NOT NULL, 
	starts_on DATE NOT NULL, 
	status VARCHAR(8) NOT NULL, 
	proposed_by BINARY(16), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	note VARCHAR(500), 
	award_id BINARY(16), 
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
	CONSTRAINT pk_army_concession PRIMARY KEY (id), 
	CONSTRAINT ck_army_concession_status CHECK (status IN ('proposed', 'approved', 'rejected', 'ended')), 
	CONSTRAINT fk_army_concession_ward_id_army_ward FOREIGN KEY(ward_id) REFERENCES acad.army_ward (id), 
	CONSTRAINT fk_army_concession_rule_id_army_concession_rule FOREIGN KEY(rule_id) REFERENCES fin.army_concession_rule (id), 
	CONSTRAINT fk_army_concession_award_id_funding_award FOREIGN KEY(award_id) REFERENCES fin.funding_award (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_army_concession_tenant_id_award_id ON fin.army_concession (tenant_id, award_id);

CREATE INDEX ix_army_concession_tenant_id_rule_id ON fin.army_concession (tenant_id, rule_id);

CREATE INDEX ix_army_concession_tenant_id_ward_id ON fin.army_concession (tenant_id, ward_id);

CREATE TABLE fin.invoice (
	number VARCHAR(20) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	institution_id BINARY(16) NOT NULL, 
	period_id BINARY(16) NOT NULL, 
	run_id BINARY(16), 
	currency VARCHAR(3) NOT NULL, 
	gross_minor BIGINT NOT NULL, 
	discount_minor BIGINT NOT NULL, 
	funded_minor BIGINT NOT NULL, 
	liability_minor BIGINT NOT NULL, 
	paid_minor BIGINT NOT NULL, 
	credited_minor BIGINT NOT NULL, 
	issued_on DATE NOT NULL, 
	due_on DATE NOT NULL, 
	status VARCHAR(6) NOT NULL, 
	void_reason VARCHAR(200), 
	overdue_flagged_at DATETIME(6), 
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
	CONSTRAINT pk_invoice PRIMARY KEY (id), 
	CONSTRAINT uq_invoice_tenant_id_number UNIQUE (tenant_id, number), 
	CONSTRAINT uq_invoice_tenant_id_learner_id_institution_id_period_id UNIQUE (tenant_id, learner_id, institution_id, period_id), 
	CONSTRAINT ck_invoice_status CHECK (status IN ('open','paid','void')), 
	CONSTRAINT fk_invoice_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_invoice_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_invoice_period_id_academic_period FOREIGN KEY(period_id) REFERENCES acad.academic_period (id), 
	CONSTRAINT fk_invoice_run_id_billing_run FOREIGN KEY(run_id) REFERENCES fin.billing_run (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_invoice_tenant_id_institution_id_period_id ON fin.invoice (tenant_id, institution_id, period_id);

CREATE TABLE fin.credit_note (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	number VARCHAR(20) NOT NULL, 
	invoice_id BINARY(16) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	reason VARCHAR(200) NOT NULL, 
	by_user BINARY(16), 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_credit_note PRIMARY KEY (id), 
	CONSTRAINT uq_credit_note_tenant_id_number UNIQUE (tenant_id, number), 
	CONSTRAINT fk_credit_note_invoice_id_invoice FOREIGN KEY(invoice_id) REFERENCES fin.invoice (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_credit_note_tenant_id_invoice_id ON fin.credit_note (tenant_id, invoice_id);

CREATE TABLE fin.credit_note_request (
	invoice_id BINARY(16) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	reason VARCHAR(200) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	requested_by BINARY(16), 
	requested_at DATETIME(6) NOT NULL, 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	decision_note VARCHAR(300), 
	credit_note_id BINARY(16), 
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
	CONSTRAINT pk_credit_note_request PRIMARY KEY (id), 
	CONSTRAINT ck_credit_note_request_status CHECK (status IN ('pending','approved','rejected')), 
	CONSTRAINT ck_credit_note_request_amount CHECK (amount_minor > 0), 
	CONSTRAINT fk_credit_note_request_invoice_id_invoice FOREIGN KEY(invoice_id) REFERENCES fin.invoice (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_credit_note_request_tenant_id_invoice_id_status ON fin.credit_note_request (tenant_id, invoice_id, status);

CREATE TABLE fin.instalment_plan (
	invoice_id BINARY(16) NOT NULL, 
	instalments JSON NOT NULL, 
	agreed_by BINARY(16), 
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
	CONSTRAINT pk_instalment_plan PRIMARY KEY (id), 
	CONSTRAINT uq_instalment_plan_tenant_id_invoice_id UNIQUE (tenant_id, invoice_id), 
	CONSTRAINT fk_instalment_plan_invoice_id_invoice FOREIGN KEY(invoice_id) REFERENCES fin.invoice (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE fin.invoice_line (
	invoice_id BINARY(16) NOT NULL, 
	charge_code VARCHAR(20) NOT NULL, 
	description VARCHAR(120) NOT NULL, 
	rule_id BINARY(16), 
	gross_minor BIGINT NOT NULL, 
	discount_minor BIGINT NOT NULL, 
	funding JSON NOT NULL, 
	liability_minor BIGINT NOT NULL, 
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
	CONSTRAINT pk_invoice_line PRIMARY KEY (id), 
	CONSTRAINT fk_invoice_line_invoice_id_invoice FOREIGN KEY(invoice_id) REFERENCES fin.invoice (id), 
	CONSTRAINT fk_invoice_line_rule_id_fee_rule FOREIGN KEY(rule_id) REFERENCES fin.fee_rule (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_invoice_line_tenant_id_invoice_id ON fin.invoice_line (tenant_id, invoice_id);

CREATE TABLE fin.payment (
	channel VARCHAR(14) NOT NULL, 
	gateway_ref VARCHAR(64) NOT NULL, 
	reference VARCHAR(40), 
	learner_id BINARY(16), 
	invoice_id BINARY(16), 
	amount_minor BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	fx_rate VARCHAR(24), 
	payer_name VARCHAR(120), 
	payer_contact VARCHAR(254), 
	status VARCHAR(10) NOT NULL, 
	received_at DATETIME(6) NOT NULL, 
	confirmed_at DATETIME(6), 
	receipt_number VARCHAR(20), 
	recorded_by BINARY(16), 
	possible_duplicate_of BINARY(16), 
	unallocated_minor BIGINT NOT NULL, 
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
	CONSTRAINT pk_payment PRIMARY KEY (id), 
	CONSTRAINT uq_payment_tenant_id_gateway_ref UNIQUE (tenant_id, gateway_ref), 
	CONSTRAINT uq_payment_tenant_id_receipt_number UNIQUE (tenant_id, receipt_number), 
	CONSTRAINT ck_payment_channel CHECK (channel IN ('paystack','remita','flutterwave','bank_transfer','cash','cheque','pos')), 
	CONSTRAINT ck_payment_status CHECK (status IN ('pending','confirmed','failed','refunded')), 
	CONSTRAINT ck_payment_amount CHECK (amount_minor > 0), 
	CONSTRAINT fk_payment_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_payment_invoice_id_invoice FOREIGN KEY(invoice_id) REFERENCES fin.invoice (id), 
	CONSTRAINT fk_payment_possible_duplicate_of_payment FOREIGN KEY(possible_duplicate_of) REFERENCES fin.payment (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_payment_tenant_id_learner_id ON fin.payment (tenant_id, learner_id);

CREATE TABLE fin.allocation (
	id BINARY(16) NOT NULL, 
	tenant_id BINARY(16) NOT NULL, 
	payment_id BINARY(16) NOT NULL, 
	invoice_id BINARY(16) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	by_user BINARY(16), 
	at DATETIME(6) NOT NULL, 
	CONSTRAINT pk_allocation PRIMARY KEY (id), 
	CONSTRAINT fk_allocation_payment_id_payment FOREIGN KEY(payment_id) REFERENCES fin.payment (id), 
	CONSTRAINT fk_allocation_invoice_id_invoice FOREIGN KEY(invoice_id) REFERENCES fin.invoice (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_allocation_tenant_id_invoice_id ON fin.allocation (tenant_id, invoice_id);

CREATE TABLE fin.deposit_claim (
	institution_id BINARY(16) NOT NULL, 
	invoice_id BINARY(16) NOT NULL, 
	learner_id BINARY(16) NOT NULL, 
	channel VARCHAR(14) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	reference VARCHAR(64) NOT NULL, 
	paid_on DATE NOT NULL, 
	payer_name VARCHAR(120), 
	proof_key VARCHAR(200), 
	proof_mime VARCHAR(32), 
	proof_scan VARCHAR(8), 
	status VARCHAR(10) NOT NULL, 
	recorded_by BINARY(16), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
	reason VARCHAR(300), 
	payment_id BINARY(16), 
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
	CONSTRAINT pk_deposit_claim PRIMARY KEY (id), 
	CONSTRAINT uq_deposit_claim_tenant_id_reference UNIQUE (tenant_id, reference), 
	CONSTRAINT ck_deposit_claim_channel CHECK (channel IN ('bank_transfer','cash_deposit')), 
	CONSTRAINT ck_deposit_claim_status CHECK (status IN ('pending','authorised','rejected')), 
	CONSTRAINT ck_deposit_claim_amount CHECK (amount_minor > 0), 
	CONSTRAINT ck_deposit_claim_proof_scan CHECK (proof_scan IN ('clean','pending')), 
	CONSTRAINT fk_deposit_claim_institution_id_institution FOREIGN KEY(institution_id) REFERENCES org.institution (id), 
	CONSTRAINT fk_deposit_claim_invoice_id_invoice FOREIGN KEY(invoice_id) REFERENCES fin.invoice (id), 
	CONSTRAINT fk_deposit_claim_learner_id_learner FOREIGN KEY(learner_id) REFERENCES acad.learner (id), 
	CONSTRAINT fk_deposit_claim_payment_id_payment FOREIGN KEY(payment_id) REFERENCES fin.payment (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE INDEX ix_deposit_claim_tenant_id_institution_id_status ON fin.deposit_claim (tenant_id, institution_id, status);

CREATE TABLE fin.refund (
	payment_id BINARY(16) NOT NULL, 
	amount_minor BIGINT NOT NULL, 
	reason VARCHAR(200) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	requested_by BINARY(16), 
	decided_by BINARY(16), 
	decided_at DATETIME(6), 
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
	CONSTRAINT pk_refund PRIMARY KEY (id), 
	CONSTRAINT ck_refund_status CHECK (status IN ('requested','approved','rejected')), 
	CONSTRAINT ck_refund_amount CHECK (amount_minor > 0), 
	CONSTRAINT fk_refund_payment_id_payment FOREIGN KEY(payment_id) REFERENCES fin.payment (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
