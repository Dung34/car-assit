-- PostgreSQL 16. Snapshot DDL owned by Alembic revision w04_history.
CREATE TABLE conversations (
    conversation_id text PRIMARY KEY CHECK (length(conversation_id) BETWEEN 1 AND 100),
    owner_token_digest bytea NOT NULL CHECK (octet_length(owner_token_digest) = 32),
    next_message_seq bigint NOT NULL DEFAULT 1 CHECK (next_message_seq > 0),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX conversations_owner_idx ON conversations (owner_token_digest, created_at DESC);

CREATE TABLE conversation_messages (
    message_id uuid PRIMARY KEY,
    conversation_id text NOT NULL REFERENCES conversations ON DELETE CASCADE,
    seq bigint NOT NULL CHECK (seq > 0),
    request_id text NOT NULL CHECK (length(request_id) BETWEEN 1 AND 100),
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content_masked text NOT NULL,
    display_data jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(display_data) = 'object'),
    trace_id text,
    mask_version text NOT NULL CHECK (length(mask_version) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (conversation_id, seq),
    UNIQUE (conversation_id, request_id, role),
    UNIQUE (conversation_id, message_id)
);
CREATE INDEX conversation_messages_trace_idx ON conversation_messages (trace_id)
    WHERE trace_id IS NOT NULL;

-- mode phân biệt thuộc tính có giá trị hiện tại và hành động xảy ra nhiều lần.
CREATE TABLE profile_event_types (
    event_type text PRIMARY KEY,
    category text NOT NULL CHECK (category IN (
        'customer_profile', 'customer_need', 'preference', 'intent', 'product_interest',
        'consideration', 'concern', 'objection', 'sales_action', 'conversion', 'support'
    )),
    mode text NOT NULL CHECK (mode IN ('state', 'occurrence')),
    UNIQUE (event_type, mode)
);

-- Danh mục mẫu. Backend cần schema payload và danh sách attribute_key cho từng loại.
INSERT INTO profile_event_types (event_type, category, mode) VALUES
    ('vehicle_owned', 'customer_profile', 'state'),
    ('usage_environment_identified', 'customer_need', 'state'),
    ('budget_provided', 'preference', 'state'),
    ('purchase_timeline_updated', 'intent', 'state'),
    ('vehicle_interested', 'product_interest', 'state'),
    ('vehicle_shortlisted', 'consideration', 'state'),
    ('price_concern', 'concern', 'state'),
    ('price_objection', 'objection', 'state'),
    ('quotation_requested', 'sales_action', 'occurrence'),
    ('booking_requested', 'conversion', 'occurrence'),
    ('warranty_asked', 'support', 'occurrence');

-- Một revision thay thế toàn bộ kết quả trích xuất của một tin user.
CREATE TABLE profile_extraction_runs (
    run_id uuid PRIMARY KEY,
    conversation_id text NOT NULL,
    anchor_message_id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    idempotency_key text NOT NULL CHECK (length(idempotency_key) > 0),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'published', 'superseded', 'failed')),
    extractor_version text NOT NULL CHECK (length(extractor_version) > 0),
    model_name text NOT NULL CHECK (length(model_name) > 0),
    mask_version text NOT NULL CHECK (length(mask_version) > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    FOREIGN KEY (conversation_id, anchor_message_id)
        REFERENCES conversation_messages (conversation_id, message_id) ON DELETE CASCADE,
    UNIQUE (conversation_id, anchor_message_id, revision),
    UNIQUE (conversation_id, idempotency_key),
    UNIQUE (conversation_id, run_id),
    CHECK (status NOT IN ('published', 'superseded') OR published_at IS NOT NULL)
);
CREATE UNIQUE INDEX profile_one_published_run_idx
    ON profile_extraction_runs (conversation_id, anchor_message_id)
    WHERE status = 'published';

CREATE TABLE conversation_profile_events (
    event_id uuid PRIMARY KEY,
    conversation_id text NOT NULL,
    run_id uuid NOT NULL,
    event_key text NOT NULL CHECK (length(event_key) > 0),
    event_type text NOT NULL,
    mode text NOT NULL,
    attribute_key text NOT NULL CHECK (length(attribute_key) > 0),
    -- 'customer' cho ngân sách chung, 'vehicle:vf5' cho mối quan tâm riêng VF 5.
    subject_key text NOT NULL CHECK (length(subject_key) > 0),
    operation text NOT NULL CHECK (operation IN ('set', 'retract', 'record')),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    assertion_type text NOT NULL CHECK (assertion_type IN ('explicit', 'inferred')),
    application_status text NOT NULL CHECK (application_status IN ('accepted', 'proposed', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (event_type, mode) REFERENCES profile_event_types (event_type, mode),
    FOREIGN KEY (conversation_id, run_id)
        REFERENCES profile_extraction_runs (conversation_id, run_id) ON DELETE CASCADE,
    UNIQUE (conversation_id, event_id),
    UNIQUE (run_id, event_key),
    CHECK ((mode = 'state' AND operation IN ('set', 'retract'))
        OR (mode = 'occurrence' AND operation = 'record'))
);
CREATE UNIQUE INDEX profile_one_state_per_run_idx
    ON conversation_profile_events (run_id, attribute_key, subject_key)
    WHERE mode = 'state';
CREATE INDEX profile_events_history_idx
    ON conversation_profile_events (conversation_id, attribute_key, subject_key);

-- Nhiều đoạn bằng chứng, từ nhiều tin trong cùng conversation.
CREATE TABLE profile_event_evidence (
    event_id uuid NOT NULL,
    conversation_id text NOT NULL,
    message_id uuid NOT NULL,
    evidence_role text NOT NULL CHECK (evidence_role IN ('support', 'context')),
    quote_start integer NOT NULL CHECK (quote_start >= 0),
    quote_end integer NOT NULL CHECK (quote_end > quote_start),
    quote_masked text NOT NULL CHECK (length(quote_masked) > 0),
    PRIMARY KEY (event_id, message_id, quote_start, quote_end),
    FOREIGN KEY (conversation_id, event_id)
        REFERENCES conversation_profile_events (conversation_id, event_id) ON DELETE CASCADE,
    FOREIGN KEY (conversation_id, message_id)
        REFERENCES conversation_messages (conversation_id, message_id) ON DELETE CASCADE
);
CREATE INDEX profile_evidence_message_idx ON profile_event_evidence (conversation_id, message_id);

-- Điểm xuất bản kết quả. Gọi trong transaction, sau khi service validate JSON và mask PII.
-- Chỉ service được ghi các bảng này. Sau publish, sửa kết quả bằng revision mới.
CREATE FUNCTION publish_profile_run(target_run uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    target profile_extraction_runs%ROWTYPE;
    anchor_seq bigint;
    anchor_role text;
BEGIN
    -- Cùng khóa với thao tác thêm tin và xóa conversation.
    PERFORM 1 FROM conversations WHERE conversation_id = (
        SELECT conversation_id FROM profile_extraction_runs WHERE run_id = target_run
    ) FOR UPDATE;
    SELECT * INTO STRICT target FROM profile_extraction_runs WHERE run_id = target_run FOR UPDATE;
    IF target.status = 'published' THEN RETURN; END IF;
    IF target.status <> 'pending' THEN
        RAISE EXCEPTION 'Only pending runs can be published';
    END IF;
    SELECT seq, role INTO anchor_seq, anchor_role FROM conversation_messages
        WHERE message_id = target.anchor_message_id;
    IF anchor_role <> 'user' THEN RAISE EXCEPTION 'Anchor must be a user message'; END IF;
    IF EXISTS (
        SELECT 1 FROM profile_extraction_runs
        WHERE conversation_id = target.conversation_id AND anchor_message_id = target.anchor_message_id
          AND status = 'published' AND revision >= target.revision
    ) THEN RAISE EXCEPTION 'A newer revision is already published'; END IF;

    IF EXISTS (
        SELECT 1 FROM conversation_profile_events e
        WHERE e.run_id = target_run AND NOT EXISTS (
            SELECT 1 FROM profile_event_evidence v
            JOIN conversation_messages m ON m.message_id = v.message_id
            WHERE v.event_id = e.event_id AND v.evidence_role = 'support'
              AND m.message_id = target.anchor_message_id AND m.role = 'user'
        )
    ) THEN RAISE EXCEPTION 'Every event requires support from its anchor user message'; END IF;

    IF EXISTS (
        SELECT 1 FROM conversation_profile_events e
        JOIN profile_event_evidence v ON v.event_id = e.event_id
        JOIN conversation_messages m ON m.message_id = v.message_id
        WHERE e.run_id = target_run AND (
            m.seq > anchor_seq OR v.quote_end > char_length(m.content_masked)
            OR substring(m.content_masked FROM v.quote_start + 1
                         FOR v.quote_end - v.quote_start) <> v.quote_masked
            OR (v.evidence_role = 'support' AND m.role <> 'user')
        )
    ) THEN RAISE EXCEPTION 'Evidence has invalid quote, role or message order'; END IF;

    UPDATE profile_extraction_runs SET status = 'superseded'
        WHERE conversation_id = target.conversation_id
          AND anchor_message_id = target.anchor_message_id AND status = 'published';
    UPDATE profile_extraction_runs SET status = 'published', published_at = now()
        WHERE run_id = target_run;
END;
$$;

-- Khóa sửa/xóa sự kiện và bằng chứng sau xuất bản. Xóa cả conversation vẫn cascade.
CREATE FUNCTION protect_published_profile_data() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    event_uuid uuid;
    parent_run uuid;
    parent_conversation text;
BEGIN
    IF TG_TABLE_NAME = 'conversation_profile_events' THEN
        IF TG_OP <> 'INSERT' THEN
            parent_run := OLD.run_id;
            parent_conversation := OLD.conversation_id;
            IF EXISTS (SELECT 1 FROM conversations WHERE conversation_id = parent_conversation)
               AND EXISTS (SELECT 1 FROM profile_extraction_runs
                           WHERE run_id = parent_run AND status <> 'pending') THEN
                RAISE EXCEPTION 'Published profile data requires a new extraction revision';
            END IF;
        END IF;
        IF TG_OP <> 'DELETE' THEN parent_run := NEW.run_id; END IF;
    ELSE
        IF TG_OP <> 'INSERT' THEN
            SELECT r.run_id INTO parent_run
            FROM conversation_profile_events e
            JOIN profile_extraction_runs r ON r.run_id = e.run_id
            JOIN conversations c ON c.conversation_id = r.conversation_id
            WHERE e.event_id = OLD.event_id AND r.status <> 'pending';
            IF FOUND THEN RAISE EXCEPTION 'Published evidence is immutable'; END IF;
        END IF;
        IF TG_OP <> 'DELETE' THEN
            event_uuid := NEW.event_id;
            SELECT run_id INTO parent_run FROM conversation_profile_events WHERE event_id = event_uuid;
        END IF;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        -- Khóa ngăn publish đồng thời với việc thêm/sửa dữ liệu.
        PERFORM 1 FROM profile_extraction_runs WHERE run_id = parent_run FOR UPDATE;
        IF EXISTS (SELECT 1 FROM profile_extraction_runs
                   WHERE run_id = parent_run AND status <> 'pending') THEN
            RAISE EXCEPTION 'Only pending profile data can be changed';
        END IF;
        RETURN NEW;
    END IF;
    RETURN OLD;
END;
$$;
CREATE TRIGGER profile_events_protect
    BEFORE INSERT OR UPDATE OR DELETE ON conversation_profile_events
    FOR EACH ROW EXECUTE FUNCTION protect_published_profile_data();
CREATE TRIGGER profile_evidence_protect
    BEFORE INSERT OR UPDATE OR DELETE ON profile_event_evidence
    FOR EACH ROW EXECUTE FUNCTION protect_published_profile_data();

-- Chỉ các kết quả thuộc revision đã xuất bản mới được đọc.
CREATE VIEW conversation_profile_event_log AS
SELECT e.*, t.category, r.anchor_message_id, m.seq AS source_seq,
       coalesce((
           SELECT jsonb_agg(jsonb_build_object(
               'message_id', v.message_id, 'role', v.evidence_role,
               'quote', v.quote_masked, 'start', v.quote_start, 'end', v.quote_end
           ) ORDER BY em.seq, v.quote_start, v.quote_end)
           FROM profile_event_evidence v
           JOIN conversation_messages em ON em.message_id = v.message_id
           WHERE v.event_id = e.event_id
       ), '[]'::jsonb) AS evidence
FROM conversation_profile_events e
JOIN profile_extraction_runs r ON r.run_id = e.run_id AND r.status = 'published'
JOIN profile_event_types t ON t.event_type = e.event_type
JOIN conversation_messages m ON m.message_id = r.anchor_message_id;

-- Thuộc tính theo từng đối tượng. Đề xuất chưa chấp nhận không ghi đè hồ sơ.
CREATE VIEW conversation_profile_current AS
SELECT latest.* FROM (
    SELECT DISTINCT ON (conversation_id, attribute_key, subject_key) *
    FROM conversation_profile_event_log
    WHERE mode = 'state' AND application_status = 'accepted'
    ORDER BY conversation_id, attribute_key, subject_key, source_seq DESC
) latest
WHERE operation = 'set';

-- Mỗi thuộc tính là mảng các đối tượng, VF 5 và VF 6 giữ bằng chứng độc lập.
CREATE VIEW conversation_profile_json AS
WITH attributes AS (
    SELECT conversation_id, category, attribute_key,
        jsonb_agg(jsonb_build_object(
            'subject', subject_key, 'value', payload,
            'assertion_type', assertion_type, 'event_id', event_id,
            'evidence', evidence
        ) ORDER BY subject_key) AS items
    FROM conversation_profile_current
    GROUP BY conversation_id, category, attribute_key
), categories AS (
    SELECT conversation_id, category, jsonb_object_agg(attribute_key, items) AS attributes
    FROM attributes GROUP BY conversation_id, category
)
SELECT c.conversation_id, coalesce(
    jsonb_object_agg(g.category, g.attributes) FILTER (WHERE g.category IS NOT NULL),
    '{}'::jsonb
) AS profile
FROM conversations c LEFT JOIN categories g USING (conversation_id)
GROUP BY c.conversation_id;

ALTER TABLE profile_extraction_runs ADD attempts integer NOT NULL DEFAULT 0,
    ADD retry_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE conversation_messages ADD input_digest bytea;
CREATE INDEX profile_pending_jobs ON profile_extraction_runs(retry_at) WHERE status = 'pending';
INSERT INTO profile_event_types VALUES
('customer_need_identified', 'customer_need', 'state'),
('usage_purpose_identified', 'customer_need', 'state'),
('usage_frequency_identified', 'customer_need', 'state'),
('usage_distance_identified', 'customer_need', 'state'),
('passenger_requirement_identified', 'customer_need', 'state'),
('cargo_requirement_identified', 'customer_need', 'state'),
('vehicle_requirement_identified', 'customer_need', 'state'),
('mobility_pain_point_identified', 'customer_need', 'state'),
('brand_preferred', 'preference', 'state'),
('vehicle_type_preferred', 'preference', 'state'),
('color_preferred', 'preference', 'state'),
('feature_preferred', 'preference', 'state'),
('fuel_type_preferred', 'preference', 'state'),
('purchase_intent_created', 'intent', 'state'),
('vehicle_rejected', 'product_interest', 'state'),
('vehicle_compared', 'consideration', 'state'),
('alternative_considered', 'consideration', 'state'),
('vehicle_suitability_evaluated', 'consideration', 'state'),
('purchase_option_considered', 'consideration', 'state'),
('purchase_decision_pending', 'consideration', 'state'),
('specification_concern', 'concern', 'state'),
('feature_concern', 'concern', 'state'),
('maintenance_concern', 'concern', 'state'),
('warranty_concern', 'concern', 'state'),
('reliability_concern', 'concern', 'state'),
('resale_value_concern', 'concern', 'state'),
('financing_concern', 'concern', 'state'),
('purchase_risk_concern', 'concern', 'state'),
('fuel_consumption_concern', 'concern', 'state'),
('feature_objection', 'objection', 'state'),
('budget_objection', 'objection', 'state'),
('timing_objection', 'objection', 'state'),
('competitor_objection', 'objection', 'state'),
('purchase_objection', 'objection', 'state'),
('test_drive_requested', 'sales_action', 'occurrence'),
('sales_consultation_requested', 'sales_action', 'occurrence'),
('dealer_information_requested', 'sales_action', 'occurrence'),
('sales_contact_requested', 'sales_action', 'occurrence'),
('maintenance_asked', 'support', 'occurrence'),
('repair_asked', 'support', 'occurrence'),
('service_location_asked', 'support', 'occurrence'),
('after_sales_support_requested', 'support', 'occurrence');
