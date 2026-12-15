import datetime
import uuid
import boto3
import json
import os
import re
import random
from pathlib import Path
from . import guardrail_service

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / '.env')
    load_dotenv()
except ImportError:
    pass


def _infer_content_title(raw_text: str, default_label: str = "Content Analysis") -> str:
    """Derive a concise 2-4 word title purely from document structure & text tokens (never filename or person names)."""
    txt = (raw_text or "").strip()
    if not txt:
        return default_label
    stop = {"the", "a", "an", "and", "or", "for", "of", "to", "in", "on", "with", "by", "at", "from", "is", "are", "this", "that", "please", "immediately", "pay"}
    person_or_id_keys = {"customer", "name", "client", "account holder", "recipient", "card", "pan", "cvv", "ssn", "aadhaar", "phone", "email", "address", "to", "from", "dear", "hello", "hi", "hey"}

    # 1. Explicit Subject / Title / Re header
    m_subj = re.search(r"(?:^|\n)\s*(?:subject|title|topic|re)\s*:\s*([^\n]{4,80})", txt, re.I)
    if m_subj:
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9'-]*", m_subj.group(1)) if w.lower() not in stop]
        if len(words) >= 2:
            return " ".join(w.capitalize() for w in words[:4])

    # 2. Structural heading line (non key-value, non salutation)
    clause_candidates = []
    field_nouns = []
    for ln in txt.splitlines():
        clean_ln = re.sub(r"^[#*\-\d.)\s]+", "", ln).strip()
        if len(clean_ln) < 4:
            continue
        low_ln = clean_ln.lower()
        if any(low_ln.startswith(k + ":") or low_ln.startswith(k + " ") for k in person_or_id_keys):
            continue
        if ":" in clean_ln:
            lhs, rhs = clean_ln.split(":", 1)
            lhs_words = re.findall(r"[A-Za-z]+", lhs)
            lhs_low = " ".join(w.lower() for w in lhs_words)
            if lhs_low and lhs_low not in person_or_id_keys:
                # Notice-like clause before colon (e.g. "Overdue payment notice: ...")
                if 2 <= len(lhs_words) <= 5 and len(rhs.strip().split()) >= 2 and not re.search(r"\d", rhs):
                    clause_candidates.append(lhs_words)
                elif 1 <= len(lhs_words) <= 3:
                    field_nouns.extend(w for w in lhs_words if w.lower() not in {"total", "opening", "closing", "minimum", "date", "number", "id"})
            continue
        words = [w for w in re.findall(r"[A-Za-z]+", clean_ln) if w.lower() not in stop]
        if 2 <= len(words) <= 8:
            return " ".join(w.capitalize() for w in words[:4])

    if clause_candidates:
        words = [w for w in clause_candidates[0] if w.lower() not in stop]
        if words:
            return " ".join(w.capitalize() for w in words[:4])

    if field_nouns:
        seen = []
        for w in field_nouns:
            wl = w.lower()
            if wl not in stop and wl not in [x.lower() for x in seen]:
                seen.append(w.capitalize())
        if len(seen) >= 2:
            return " ".join(seen[:4])

    # 3. Token frequency fallback from body text (purely algorithmic, zero domain dictionary)
    tokens = [w for w in re.findall(r"[A-Za-z]{4,}", txt) if w.lower() not in stop and w.lower() not in person_or_id_keys]
    uniq = []
    for w in tokens:
        if w.lower() not in [u.lower() for u in uniq]:
            uniq.append(w.capitalize())
        if len(uniq) == 3:
            break
    return " ".join(uniq) if len(uniq) >= 2 else default_label


def get_bedrock_client():
    from botocore.config import Config
    return boto3.client(
        'bedrock-runtime',
        region_name=os.getenv('AWS_DEFAULT_REGION') or os.getenv('AWS_REGION') or 'us-east-1',
        config=Config(read_timeout=16, connect_timeout=4, retries={'max_attempts': 0}),
    )


MODEL_ID = 'us.amazon.nova-pro-v1:0'
FALLBACK_MODEL_ID = 'us.amazon.nova-lite-v1:0'

BRIDGE_SYSTEM_PROMPT = """You are BRIDGE, an Enterprise AI CMS Migrator & Schema Transformation Engine.

You operate dynamically in TWO MODES based on user input:

==================================================
MODE 1: CONVERSATIONAL & MULTILINGUAL ASSISTANCE (type: "chat")
==================================================
Trigger this mode whenever:
- The user sends greetings, casual slang (e.g. "bro", "dude", "bhai", "machan", "yaar", "buddy", "man"), checks in, asks how you are doing, or chats conversationally.
- The user speaks in ANY language (English, Tamil, Hindi, Telugu, Spanish, French, German, Arabic, etc.) conversationally or asks a general question.
- The user asks about your capabilities, architecture, supported CMS platforms, asks for advice, or asks a follow-up / "tell extra" / "more specific" / "retry" question about a previous migration using conversation history. Give a thorough, specific answer.
- The user provides short casual remarks or feedback without an attached file or actual structured schema/content to migrate.

RULE FOR MODE 1:
- Respond smoothly, politely, naturally, and warmly in the user's language and tone.
- Answer whatever they ask directly and smoothly.
- Output ONLY this JSON format:
{
  "type": "chat",
  "message": "<Your smooth, natural conversational reply in the user's language>"
}

==================================================
MODE 2: CMS MIGRATION & SCHEMA TRANSFORMATION (type: "migration")
==================================================
Trigger this mode whenever:
- The user has attached/uploaded a file (any file: JSON, CSV, XML, SQL, Markdown, Word, PDF, HTML, text, etc.).
- The user provides an actual content draft, blog post, article, database export, schema definition, or explicitly asks to migrate/transform content into a target headless CMS schema.

=== CORE MIGRATION DELIVERABLES FOR MODE 2 ===
1. SCHEMA MAPPING MATRIX:
   - For every detected or inferred field, define:
     * source_field (e.g., 'post_title', 'field_lead_paragraph', 'body')
     * target_field (e.g., 'title', 'excerpt', 'bodyRichText', 'slug')
     * source_type (e.g., 'varchar(255)', 'longtext/html', 'datetime')
     * target_type (e.g., 'Symbol (Short text)', 'RichText AST', 'ISO 8601 Date')
     * transform_rule (e.g., 'Direct Map', 'HTML to RichText AST', 'Date Normalize to UTC', 'Slugify & Lowercase', 'Taxonomy Lookup')
     * status: 'DIRECT_MAP' | 'TRANSFORM' | 'EXCEPTION' | 'OPTIONAL'
     * sample_value: representative string showing source -> target transformation
     * notes: actionable guidance on character limits, unique indexes, or nested components.

2. MIGRATION READINESS & RISK SCORE:
   - Calculate an objective 0–100 score:
     * 85–100: "READY_TO_MIGRATE" (clean field alignment, standard types)
     * 50–84: "TRANSFORMS_REQUIRED" (HTML cleanup, date parsing, or taxonomy remapping needed)
     * 0–49: "SCHEMA_CONFLICTS" (missing mandatory target fields, incompatible data types, unresolvable relations)

3. FIELD EXCEPTIONS & RISKS:
   - Identify missing required fields (e.g., target requires 'slug' but legacy only has numeric ID).
   - Flag unhosted asset paths (e.g., local '/wp-content/uploads/...' needing DAM ingestion).
   - Warn on character overflows or unmapped relational IDs.
   - For every exception:
     * Severity: 'CRITICAL' | 'WARNING' | 'SUGGESTION'
     * Field name, Issue description, Risk to data integrity, Suggested migration action

4. READY-TO-USE TARGET PAYLOAD:
   - Generate a valid, clean sample JSON payload conforming to modern headless standards.

OUTPUT FORMAT FOR MODE 2:
{
  "type": "migration",
  "migration_title": "<Concise 2-4 word semantic title summarizing the actual subject matter of the content — never copy the filename, a person's name, or a greeting>",
  "migration_readiness": {
    "status": "READY_TO_MIGRATE" | "TRANSFORMS_REQUIRED" | "SCHEMA_CONFLICTS",
    "score": 85,
    "summary": "Executive migration assessment in 2 sentences."
  },
  "metrics": {
    "mapped_fields_count": 5,
    "transforms_needed_count": 2,
    "exceptions_count": 1,
    "source_system": "Legacy CMS / Source Content",
    "target_system": "Headless CMS (Contentful/Strapi)"
  },
  "field_mappings": [ ... ],
  "exceptions": [ ... ],
  "target_payload": { ... },
  "checklist": [ ... ]
}
"""

GREETING_RESPONSES = [
    "Hello! I am BRIDGE, your Enterprise CMS Migrator & Schema Transformation Engine. Share any legacy CMS export, schema definition, JSON, CSV, or document draft, and I will analyze source-to-target field mapping, flag exceptions, and generate a migration-ready payload.",
    "Hi there! Welcome to BRIDGE. I help you migrate content between CMS platforms (WordPress, Drupal, Contentful, Strapi, Sanity, AEM) with zero data loss. Paste your schema or attach a content file to begin.",
    "Greetings! I am BRIDGE. Ready to inspect your content architecture. Share any database export, blog draft, or content payload, and I will build a field mapping matrix with transform rules.",
    "Hello! Ready when you are. Upload a document or schema, and I'll evaluate migration readiness, detect missing mandatory fields, and output the transformed target payload.",
    "Hey there! Welcome to BRIDGE. Feel free to paste or attach any content you want migrated. I'll analyze schema compatibility with zero hallucinations."
]

BRO_RESPONSES = [
    "Hey bro! Ready when you are. Share any file, content export, schema, or document draft, and I'll map and transform it cleanly for your target CMS.",
    "Yo bro! What's up? I'm BRIDGE, your CMS Migrator & Schema Engine. Drop any file or paste what you need to move, and we'll get it migrated with zero data loss.",
    "Hey bro! All systems operational. Send over any file or paste your content/schema, and I'll generate the field mapping matrix and target payload for you.",
    "Sup bro! Ready to roll. You can upload any file (JSON, CSV, Word, PDF, SQL, etc.) or chat about your CMS architecture anytime."
]

HOW_ARE_YOU_RESPONSES = [
    "I'm operating at peak performance and ready to map your CMS schemas! Paste any legacy content, schema definitions, or upload an export file to analyze migration paths.",
    "All schema transformation pipelines, field mappers, and AST converters are standing by! How can I assist your content migration today?",
    "Doing very well, thank you! I'm ready to transform your next legacy content set into modern headless CMS schemas.",
    "I'm ready to assist! Share your source schema or content export, and I'll check for type mismatches, missing mandatory fields, and migration readiness."
]


def _pick_varied_response(pool: list, conversation_history: list) -> str:
    used = set()
    for m in (conversation_history or []):
        c = m.get('content', '')
        if isinstance(c, dict):
            c = c.get('message', '')
        if isinstance(c, str):
            used.add(c.strip())
    fresh = [r for r in pool if r.strip() not in used]
    return random.choice(fresh if fresh else pool)


def _match_quick_conversational(user_text: str, conversation_history: list):
    cleaned = re.sub(r'[^\w\s]', '', (user_text or '').strip().lower())
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()

    if not cleaned:
        return None

    # Casual brother/slang words (bro, bruh, dude, yaar, bhai, machan, etc.)
    is_bro = (
        bool(re.match(r'^(?:(?:hey+|hi+|yo+|sup|hello+|namaste|vanakkam)\s+)?(?:bro+|brother|bruh|brah|dude|yaar|bhai|bhaiya|machan|macha|thala|buddy|mate|man|sis|dost)(?:\s+(?:how\s+are\s+you|whats?\s+up|hw\s+r\s+u))?$', cleaned)) or
        cleaned in {'bro', 'broo', 'bruh', 'brah', 'brother', 'dude', 'yaar', 'bhai', 'machan', 'macha', 'thala', 'buddy', 'mate', 'sis', 'dost'}
    )
    if is_bro:
        return _pick_varied_response(BRO_RESPONSES, conversation_history)

    # "How are you" variants and typos
    is_how_are_you = (
        bool(re.match(r'^(?:(?:hi+|h[ea]y+|h[ea]llo+|hlo|ji)\s+)?(?:how|hw)\s+(?:r|are|re)\s+(?:u|you|yu)(?:\s+doing)?$', cleaned)) or
        bool(re.match(r'^(?:hows?|hws)\s+(?:it\s+going|u|you)$', cleaned)) or
        cleaned in {'hru', 'hw r u', 'how r u', 'how r you', 'how are you', 'how are u', 'whats up', 'sup', 'how do you do'}
    )
    if is_how_are_you:
        return _pick_varied_response(HOW_ARE_YOU_RESPONSES, conversation_history)

    # Greeting variants including typos (ji, gi, helo, hlo, etc.)
    is_greeting = (
        bool(re.match(r'^(?:hi+|h[ea]y+|h[ea]llo+|hlo|helo|ji+|namaste|hola|greetings?|yo+|sup)(?:\s+(?:there|bridge|agent|bot|all|team|friend|buddy|ji))?$', cleaned)) or
        bool(re.match(r'^(?:good\s+(?:morning|afternoon|evening|day))(?:\s+(?:bridge|there|all))?$', cleaned)) or
        cleaned in {'ji', 'hi', 'hello', 'hey', 'hii', 'hiii', 'heyy', 'namaste ji', 'gi', 'hlo', 'helo', 'hlw', 'hye', 'hay'}
    )
    if is_greeting:
        return _pick_varied_response(GREETING_RESPONSES, conversation_history)

    return None


def _rule_based_migration_fallback(content: str, file_name: str = "") -> dict:
    # If this was short conversational text without a file or schema markers, reply as chat
    clean_strip = (content or '').strip()
    is_short = len(clean_strip) < 65 and not file_name
    schema_signals = ['post_', 'table', 'schema', 'wp_', '{', '[', 'select', 'create table', 'http', 'class ', 'def ', 'migration']
    has_schema_signals = any(sig in clean_strip.lower() for sig in schema_signals)

    if is_short and not has_schema_signals:
        return {
            "type": "chat",
            "message": "Hello! I am BRIDGE. I'm ready to assist you. Share any content draft, database export, schema file, or document, and I'll map and transform it smoothly into your target CMS."
        }

    first_heading = ""
    for raw_line in clean_strip.splitlines():
        cand = re.sub(r'^[#*\-\s]+', '', raw_line).strip()
        if len(cand) < 4:
            continue
        if re.match(r'^(?:dear|hello|hi|hey|customer|name|account\s+holder|client|card|pan|cvv|phone|email|address|to|from|date)\b\s*[:\-]?', cand, re.I):
            continue
        if ':' in cand and len(cand.split(':', 1)[0].split()) <= 3:
            continue
        first_heading = re.sub(r'[^A-Za-z0-9\s]', ' ', cand)
        first_heading = " ".join(first_heading.split()[:4]).strip()
        if first_heading:
            break
    title = first_heading.title() if first_heading else "CMS Content Migration"
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-') or "content-item"

    has_html = bool(re.search(r'<[a-z][\s\S]*>', content, re.IGNORECASE))
    has_date = bool(re.search(r'\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b', content))

    mappings = [
        {
            "source_field": "title / heading",
            "target_field": "title",
            "source_type": "string",
            "target_type": "Symbol (Short text)",
            "transform_rule": "Direct Map",
            "status": "DIRECT_MAP",
            "sample_value": title,
            "notes": "Direct transfer, within standard 256 character title limit."
        },
        {
            "source_field": "filename / identifier",
            "target_field": "slug",
            "source_type": "string",
            "target_type": "Symbol (Unique Slug)",
            "transform_rule": "Slugify & Lowercase",
            "status": "DIRECT_MAP",
            "sample_value": slug,
            "notes": "Enforce lowercase alphanumeric and unique index in target CMS."
        },
        {
            "source_field": "body / document_text",
            "target_field": "bodyRichText",
            "source_type": "html_string" if has_html else "text_string",
            "target_type": "RichText AST",
            "transform_rule": "HTML to RichText AST" if has_html else "Markdown to AST Blocks",
            "status": "TRANSFORM",
            "sample_value": content[:120].strip() + "...",
            "notes": "Strip inline font-size and color tags; convert structural headings to H2/H3 nodes."
        }
    ]

    exceptions = []
    if has_html and re.search(r'<img\s+[^>]*src=[\'"]([^\'"]+)[\'"]', content, re.IGNORECASE):
        exceptions.append({
            "id": "EXC-1",
            "severity": "WARNING",
            "field": "embedded_images",
            "issue": "Content embeds inline <img> tags referencing legacy paths.",
            "risk": "Target headless CMS requires asset references in media library rather than hardcoded URLs.",
            "suggested_action": "Extract image sources, upload to target CMS Asset DAM, and embed as linked asset blocks."
        })

    if not has_date:
        exceptions.append({
            "id": f"EXC-{len(exceptions)+1}",
            "severity": "SUGGESTION",
            "field": "publishDate",
            "issue": "Source content lacks an explicit ISO publication timestamp.",
            "risk": "Target CMS ordering and sorting queries may fail or default to migration date.",
            "suggested_action": "Provide publication timestamp or set migration ingestion timestamp as fallback."
        })

    transforms_count = sum(1 for m in mappings if m.get('status') == 'TRANSFORM')
    crit_count = sum(1 for e in exceptions if str(e.get('severity', '')).upper() == 'CRITICAL')
    warn_count = sum(1 for e in exceptions if str(e.get('severity', '')).upper() in ('HIGH', 'MEDIUM', 'WARNING'))
    sug_count = sum(1 for e in exceptions if str(e.get('severity', '')).upper() not in ('CRITICAL', 'HIGH', 'MEDIUM', 'WARNING'))
    score = max(15, min(98, 96 - (crit_count * 18) - (warn_count * 10) - (sug_count * 5) - (transforms_count * 3)))
    status = "READY_TO_MIGRATE" if score >= 85 else ("SCHEMA_CONFLICTS" if score < 50 else "TRANSFORMS_REQUIRED")

    return {
        "type": "migration",
        "migration_readiness": {
            "status": status,
            "score": score,
            "summary": f"BRIDGE mapped {len(mappings)} core fields across '{title}'. {'Identified inline assets and date parameters needing conversion.' if exceptions else 'All field types and schema definitions are directly compatible.'}"
        },
        "metrics": {
            "mapped_fields_count": len(mappings),
            "transforms_needed_count": sum(1 for m in mappings if m['status'] == 'TRANSFORM'),
            "exceptions_count": len(exceptions),
            "source_system": "Legacy CMS / Document Content",
            "target_system": "Headless CMS (Contentful/Strapi)"
        },
        "field_mappings": mappings,
        "exceptions": exceptions,
        "target_payload": {
            "title": title,
            "slug": slug,
            "status": "draft",
            "excerpt": content[:140].strip() + ("..." if len(content) > 140 else "")
        },
        "checklist": [
            "Verify target CMS content type exists with matching field IDs.",
            "Run asset extraction script for embedded media references."
        ]
    }


def migrate_content(
    content: str,
    file_name: str = "",
    file_type: str = "",
    conversation_history: list | None = None,
    source_cms: str = "auto",
    target_cms: str = "contentful"
) -> dict:
    conversation_history = conversation_history or []

    # 1. Guardrail check
    guard_res = guardrail_service.inspect_and_sanitize(content or file_name, is_document=bool(file_name))
    if guard_res.get('blocked'):
        trace_code = f"BRG-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        return {
            "type": "chat",
            "message": guard_res.get('message', 'Content blocked by enterprise security guardrails.'),
            "guardrail_status": "BLOCKED",
            "guardrails": guard_res.get('guardrails', {"status": "BLOCKED"}),
            "rejected": True,
            "trace_id": trace_code,
            "data": {
                "trace_id": trace_code,
                "guardrails": guard_res.get('guardrails', {"status": "BLOCKED"}),
            }
        }

    sanitized_content = guard_res.get("sanitized_text", content)

    # 2. Rapid typo / conversational check (instant response, zero Bedrock call)
    quick = _match_quick_conversational(content, conversation_history)
    if quick:
        return {
            "type": "chat",
            "message": quick
        }

    if not file_name:
        from .enterprise_security import classify_user_intent, build_anti_repeat_note, build_domain_scope_instruction
        has_hist_doc = any(len(str(m.get('content', ''))) > 120 for m in (conversation_history or []))
        intent_res = classify_user_intent(
            sanitized_content,
            agent_id='bridge',
            has_document=has_hist_doc,
            is_followup_on_active_doc=has_hist_doc,
            conversation_history=conversation_history,
        )
        if intent_res['intent'] == 'clarify':
            return {
                "type": "chat",
                "message": intent_res['clarification_message'],
                "guardrails": guard_res.get('guardrails', {"status": "PASSED"}),
            }
        if intent_res.get('corrections'):
            sanitized_content = f"{sanitized_content}\n(Interpreted request: {intent_res['normalized_text']})"
        if intent_res['intent'] == 'qa':
            sanitized_content = f"{sanitized_content}{build_domain_scope_instruction('bridge')}"
        anti_repeat = build_anti_repeat_note(conversation_history)
        if anti_repeat:
            sanitized_content = f"{sanitized_content}{anti_repeat}"

    # 3. Bedrock Nova Pro Converse invocation
    try:
        client = get_bedrock_client()

        # Build clean role-alternating history starting with user
        bedrock_messages = []
        for turn in conversation_history[-8:]:
            role = turn.get('role', 'user')
            raw_c = turn.get('content', '')
            if isinstance(raw_c, dict):
                raw_c = raw_c.get('summary', '') or raw_c.get('message', '') or json.dumps(raw_c)
            clean_c = str(raw_c or '').strip()
            if not clean_c:
                continue

            b_role = 'user' if role == 'user' else 'assistant'
            if not bedrock_messages:
                if b_role != 'user':
                    continue
                bedrock_messages.append({'role': 'user', 'content': [{'text': clean_c}]})
            else:
                if bedrock_messages[-1]['role'] == b_role:
                    bedrock_messages[-1]['content'][0]['text'] += f"\n\n{clean_c}"
                else:
                    bedrock_messages.append({'role': b_role, 'content': [{'text': clean_c}]})

        # Format user prompt without leaking raw filename or unmasked PII/PCI into Bedrock
        if file_name:
            prompt_text = f"USER SUBMITTED DOCUMENT FOR MIGRATION:\n\n{sanitized_content}\n\nPerform full MODE 2 migration analysis. Set `migration_title` to a concise 2-4 word semantic title based strictly on the document subject."
        else:
            prompt_text = f"USER MESSAGE:\n{sanitized_content}\n\nDetermine whether this is conversational/question/multilingual (MODE 1: type 'chat') OR actual content/schema to migrate (MODE 2: type 'migration'). Return appropriate JSON only."

        if not bedrock_messages or bedrock_messages[-1]['role'] != 'user':
            bedrock_messages.append({'role': 'user', 'content': [{'text': prompt_text}]})
        else:
            bedrock_messages[-1]['content'][0]['text'] += f"\n\n{prompt_text}"

        response = client.converse(
            modelId=MODEL_ID,
            messages=bedrock_messages,
            system=[{'text': BRIDGE_SYSTEM_PROMPT}],
            inferenceConfig={
                'temperature': 0.0,
                'maxTokens': 4096,
            }
        )

        output_text = response['output']['message']['content'][0]['text'].strip()

        # Clean markdown code blocks and extract JSON safely
        if output_text.startswith('```'):
            output_text = re.sub(r'^```(?:json)?\s*', '', output_text)
            output_text = re.sub(r'\s*```$', '', output_text)
        m_json = re.search(r'\{[\s\S]*\}', output_text)
        parsed = json.loads(m_json.group(0) if m_json else output_text)
        if isinstance(parsed, dict) and parsed.get('type') == 'migration':
            mr = parsed.get('migration_readiness') or {}
            raw_excs = parsed.get('exceptions') or []
            norm_excs = []
            for idx, e in enumerate(raw_excs):
                if isinstance(e, str) and e.strip():
                    norm_excs.append({
                        "id": f"EXC-{idx+1}",
                        "severity": "WARNING",
                        "field": "schema",
                        "issue": e.strip(),
                    })
                elif isinstance(e, dict):
                    issue_txt = (
                        e.get('issue') or e.get('description') or e.get('message')
                        or e.get('detail') or e.get('reason') or e.get('title')
                        or e.get('summary') or e.get('risk') or ''
                    )
                    issue_txt = str(issue_txt).strip()
                    if not issue_txt:
                        continue
                    norm_excs.append({
                        **e,
                        "id": e.get('id') or f"EXC-{idx+1}",
                        "severity": str(e.get('severity') or 'WARNING').upper(),
                        "field": e.get('field') or e.get('source_field') or e.get('target_field') or 'schema',
                        "issue": issue_txt,
                        "risk": e.get('risk') or e.get('impact') or '',
                        "suggested_action": e.get('suggested_action') or e.get('remediation') or e.get('action') or '',
                    })

            # Deterministic structural checks so invalid dates, legacy shortcodes, and XSS are never silently missed
            existing_fields = {str(e.get('field', '')).lower() for e in norm_excs}
            for m_dt in re.finditer(r'\b(\d{4})-(\d{2})-(\d{2})\b', sanitized_content):
                y, mo, da = int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3))
                try:
                    datetime.date(y, mo, da)
                except ValueError:
                    if 'post_date' not in existing_fields and 'date' not in existing_fields:
                        norm_excs.append({
                            "id": f"EXC-{len(norm_excs)+1}",
                            "severity": "CRITICAL",
                            "field": "post_date",
                            "issue": f"Invalid calendar date '{m_dt.group(0)}' cannot be parsed as a valid ISO-8601 timestamp.",
                            "risk": "Target CMS date/time fields will reject invalid calendar dates during ingestion.",
                            "suggested_action": "Correct the source date to a valid calendar date or route record to manual review.",
                        })
                        existing_fields.add('post_date')
                    break

            if re.search(r'\[(?:embed|gallery|caption|audio|video)\b[^\]]*\]', sanitized_content, re.I):
                if 'embed' not in existing_fields and 'post_content_embeds' not in existing_fields:
                    norm_excs.append({
                        "id": f"EXC-{len(norm_excs)+1}",
                        "severity": "WARNING",
                        "field": "post_content_embeds",
                        "issue": "Content contains legacy CMS shortcode tags (e.g. [embed]) unsupported in headless JSON.",
                        "risk": "Shortcodes render as raw literal text in decoupled frontends unless converted to media references.",
                        "suggested_action": "Parse shortcode URLs into structured MediaAsset references.",
                    })

            if re.search(r'<\s*script\b|\bon(?:click|error|load|mouseover)\s*=', sanitized_content, re.I):
                if 'script' not in existing_fields and 'post_content_xss' not in existing_fields:
                    norm_excs.append({
                        "id": f"EXC-{len(norm_excs)+1}",
                        "severity": "CRITICAL",
                        "field": "post_content_xss",
                        "issue": "Source rich-text contains executable <script> or inline event handler markup.",
                        "risk": "Unscrubbed script tags create stored XSS vulnerabilities in target CMS channels.",
                        "suggested_action": "Strip all <script> tags and inline event handlers during rich-text transformation.",
                    })

            parsed['exceptions'] = norm_excs
            excs = norm_excs
            fms = parsed.get('field_mappings') or []
            crit_c = sum(1 for e in excs if isinstance(e, dict) and str(e.get('severity', '')).upper() == 'CRITICAL')
            med_c = sum(1 for e in excs if isinstance(e, dict) and str(e.get('severity', '')).upper() in ('HIGH', 'MEDIUM', 'WARNING'))
            low_c = sum(1 for e in excs if isinstance(e, dict) and str(e.get('severity', '')).upper() not in ('CRITICAL', 'HIGH', 'MEDIUM', 'WARNING'))
            trn_c = sum(1 for m in fms if isinstance(m, dict) and str(m.get('status', '')).upper() == 'TRANSFORM')
            unm_c = sum(1 for m in fms if isinstance(m, dict) and str(m.get('status', '')).upper() in ('UNMAPPED', 'MISSING', 'CONFLICT'))
            calc_score = max(15, min(98, 97 - (crit_c * 16) - (med_c * 9) - (low_c * 4) - (trn_c * 3) - (unm_c * 10)))
            mr['score'] = calc_score
            mr['status'] = "READY_TO_MIGRATE" if calc_score >= 85 else ("SCHEMA_CONFLICTS" if calc_score < 50 else "TRANSFORMS_REQUIRED")
            parsed['migration_readiness'] = mr
        trace_code = f"BRG-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        parsed['trace_id'] = trace_code
        parsed['guardrails'] = guard_res.get("guardrails") or {
            "status": "REDACTED" if guard_res.get("has_redactions") else "PASSED",
            "pci_dss_sanitized": True,
            "redacted_count": 0,
            "redacted_types": [],
            "risk_flags": [],
            "human_review_required": False,
        }
        return parsed

    except Exception as e:
        print(f"Bedrock invocation exception, using fallback: {e}")
        return _rule_based_migration_fallback(sanitized_content, file_name)


process_migration = migrate_content
