import { Component, useState } from 'react'

// Coerces any AI-returned value into renderable text so unexpected shapes (objects/arrays) never crash React.
function toText(value, fallback = '') {
  if (value === null || value === undefined || value === false) return fallback
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) return value.map(v => toText(v)).filter(Boolean).join(', ') || fallback
  if (typeof value === 'object') {
    const preferred = value.text ?? value.name ?? value.value ?? value.label ?? value.title ?? value.description ?? value.issue ?? value.message
    if (preferred !== undefined && preferred !== value) return toText(preferred, fallback)
    try { return JSON.stringify(value) } catch { return fallback }
  }
  return String(value)
}

class ResultErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }
  static getDerivedStateFromError(error) {
    return { error }
  }
  componentDidCatch(error, info) {
    console.error('BridgeResultCard render error:', error, info)
  }
  render() {
    if (this.state.error) {
      const data = this.props.data || {}
      const msg = toText(data.message) || toText(data.migration_readiness?.summary)
      return (
        <div className="bridgeChatReply">
          <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.65, fontSize: '14.5px', color: '#f0f7ff' }}>
            {msg || 'BRIDGE received a response in an unexpected format and could not display it. Please retry.'}
          </div>
        </div>
      )
    }
    return this.props.children
  }
}

function parseRejection(data) {
  const rej = data?.rejection_details || {}
  const msg = typeof data?.message === 'string' ? data.message : ''
  let title = rej.title || data?.title || ''
  let filename = rej.filename || data?.filename || data?.document?.filename || data?.document_metadata?.filename || 'Uploaded File'
  let reason = rej.reason || rej.why || ''
  let technicalDetail = rej.technical_detail || ''
  let supported = rej.supported_formats || ''
  let howToFix = rej.how_to_fix || ''

  if (msg.includes('•') || (!reason && msg.includes('File Not Accepted'))) {
    const parts = msg.split(/\s*•\s*/)
    parts.forEach((p, idx) => {
      const part = p.trim()
      if (idx === 0 && !title) {
        title = part
      } else if (part.toLowerCase().startsWith('file:') && !filename) {
        filename = part.substring(part.indexOf(':') + 1).trim()
      } else if (part.toLowerCase().includes('why it was not accepted:') && !reason) {
        reason = part.substring(part.indexOf(':') + 1).trim()
      } else if (part.toLowerCase().includes('technical details:') && !technicalDetail) {
        technicalDetail = part.substring(part.indexOf(':') + 1).trim()
      } else if (part.toLowerCase().includes('supported formats') && !supported) {
        supported = part.substring(part.indexOf(':') + 1).trim()
      } else if (part.toLowerCase().includes('how to fix') && !howToFix) {
        howToFix = part.substring(part.indexOf(':') + 1).trim()
      }
    })
  }
  if (!title) title = 'File Not Accepted'
    const isSecurity = /credential|secret|access key|password|token/i.test(title + ' ' + reason);
  let reasonLabel = isSecurity ? 'Security & Policy Violation' : 'Reason for Rejection';
  const isFormatIssue = /format|extension|unsupported|binary|unreadable|corrupt|container|mime/i.test(title + ' ' + reason + ' ' + technicalDetail) && !isSecurity && !/empty|blank/i.test(title + ' ' + reason);
  return { title, filename, reason, reasonLabel, technicalDetail, supported: isFormatIssue ? supported : '', howToFix }
}


function GuardrailAlertCard({ data, guardrails }) {
  const rd = data?.rejection_details || {};
  const g = guardrails || data?.guardrails || {};
  const action = g.action || '';
  const defaultTitle = action === 'BLOCKED_PROMPT_INJECTION'
    ? 'Prompt Injection Detected'
    : action === 'BLOCKED_SENSITIVE_CREDENTIALS'
      ? 'Sensitive Credentials Detected'
      : action === 'BLOCKED_UNWANTED_CONTENT'
        ? 'Unsafe Request Blocked'
        : 'Security Policy Violation';
  const rawTitle = rd.title || defaultTitle;
  const fname = rd.filename || data?.document?.filename || '';
  const title = fname ? `File Not Accepted — ${rawTitle}` : rawTitle;
  const code = 'BLOCKED';
  const rawReason = rd.reason || data?.message || 'This request could not be processed due to security policy.';
  const reason = String(rawReason).replace(/^(?:Security(?:\s*&\s*Credential)?|AI Safety)\s+Guardrail\s+Block:\s*/i, '').trim();
  const defaultFix = action === 'BLOCKED_PROMPT_INJECTION'
    ? 'Remove embedded system instructions, hidden overrides, or encoded prompt directives and submit a clean request.'
    : action === 'BLOCKED_SENSITIVE_CREDENTIALS'
      ? 'Remove live API keys, private keys, or cloud credentials before submitting.'
      : action === 'BLOCKED_UNWANTED_CONTENT'
        ? 'Rephrase your request to focus on legitimate business document analysis or communication.'
        : '';
  const fix = rd.how_to_fix || defaultFix;
  const sizeBytes = rd.size_bytes ?? data?.document?.size;
  const sizeLabel = typeof sizeBytes === 'number'
    ? (sizeBytes < 1024 ? `${sizeBytes} B` : sizeBytes < 1048576 ? `${(sizeBytes / 1024).toFixed(1)} KB` : `${(sizeBytes / 1048576).toFixed(2)} MB`)
    : '';

  return (
    <div className="guardrailAlertCard" style={{
      border: '1px solid rgba(248, 113, 113, 0.42)',
      background: 'linear-gradient(135deg, rgba(127, 29, 29, 0.24), rgba(7, 24, 42, 0.95))',
      borderRadius: '14px',
      padding: '14px 16px',
      color: '#eef6ff',
      display: 'flex',
      flexDirection: 'column',
      gap: '10px',
    }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontWeight: 700, fontSize: '14px', color: '#fecaca' }}>
          <span aria-hidden="true">🛡️</span>
          <span>{title}</span>
        </div>
        <span style={{
          fontSize: '10.5px',
          fontWeight: 700,
          letterSpacing: '0.04em',
          padding: '2px 8px',
          borderRadius: '999px',
          background: 'rgba(248, 113, 113, 0.16)',
          border: '1px solid rgba(248, 113, 113, 0.45)',
          color: '#fca5a5',
        }}>
          {code}
        </span>
      </div>
      {fname && (
        <div style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '6px',
          alignSelf: 'flex-start',
          fontSize: '11.5px',
          padding: '3px 9px',
          borderRadius: '8px',
          background: 'rgba(15, 23, 42, 0.7)',
          border: '1px solid rgba(148, 163, 184, 0.25)',
          color: '#cbd5e1',
        }}>
          <span>📄 {fname}{sizeLabel ? ` · ${sizeLabel}` : ''}</span>
        </div>
      )}
      <div style={{ fontSize: '13px', lineHeight: 1.55, color: '#e2e8f0' }}>
        {reason}
      </div>
      {fix && (
        <div style={{
          fontSize: '12px',
          lineHeight: 1.45,
          color: '#bae6fd',
          background: 'rgba(56, 189, 248, 0.08)',
          borderLeft: '3px solid #38bdf8',
          padding: '7px 10px',
          borderRadius: '6px',
        }}>
          {fix}
        </div>
      )}
    </div>
  );
}

function _InnerBridgeResultCard({ data, guardrails: propGuardrails }) {
  const [showRiskFlags, setShowRiskFlags] = useState(false)
  const [copiedPayload, setCopiedPayload] = useState(false)
  const [activeTab, setActiveTab] = useState('mappings') // 'mappings' | 'payload' | 'exceptions'

  if (!data) return null
  const guardrails = propGuardrails || data?.guardrails || {}
  const traceId = data?.trace_id || guardrails?.trace_id || ''

  // 1. Structured File Rejection Card
  if (data.rejected || data.rejection_details || (typeof data.message === 'string' && data.message.includes('File Not Accepted'))) {
    const rej = parseRejection(data)
    const title = rej.title
    const filename = rej.filename
    const reason = rej.reason
    const technicalDetail = rej.technicalDetail
    const supported = rej.supported
    const howToFix = rej.howToFix

    return (
      <div className="bridgeRejectionCard">
        <div className="bridgeRejectionHeader">
          <div className="bridgeRejectionBadge">
            <span className="rejectionDot" />
            ⚠️ {title}
          </div>
          <span className="bridgeRejectionFile">
            📄 {filename} {rej.detected_type ? `(${rej.detected_type})` : ''}
          </span>
        </div>

        <div className="bridgeRejectionBody">
          {reason && (
            <div className="rejectionSection">
              <span className="rejectionLabel">{rej.reasonLabel || 'Reason for Rejection'}</span>
              <p className="rejectionValue">{reason}</p>
            </div>
          )}

          {technicalDetail && (
            <div className="rejectionSection">
              <span className="rejectionLabel">Technical Details</span>
              <p className="rejectionValue mono">{technicalDetail}</p>
            </div>
          )}

          {supported && (
            <div className="rejectionSection">
              <span className="rejectionLabel">Supported Formats for BRIDGE</span>
              <p className="rejectionValue">{supported}</p>
            </div>
          )}

          {howToFix && (
            <div className="rejectionSection fixSection">
              <span className="rejectionLabel">How to Fix & Re-upload</span>
              <p className="rejectionValue">{howToFix}</p>
            </div>
          )}

          {!reason && (
            <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.6, fontSize: '13.5px', color: '#e2e8f0' }}>
              {toText(data.message)}
            </div>
          )}
        </div>
      </div>
    )
  }

  // 2. Fallback to plain conversational response if not a migration structure
  if (data.type === 'chat' || (!data.migration_readiness && data.message)) {
    return (
      <div className="bridgeChatReply">
        {guardrails?.status === 'BLOCKED' && (
          <div style={{ marginBottom: '12px' }}>
            <span
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '4px 12px',
                borderRadius: '999px',
                fontSize: '11.5px',
                fontWeight: 700,
                background: 'rgba(239, 68, 68, 0.22)',
                color: '#f87171',
                border: '1px solid rgba(239, 68, 68, 0.65)'
              }}
            >
              <span>🛡️</span>
              <span>Guardrails: Blocked ({guardrails.triggered_rule || guardrails.rejection_reason || 'Policy Violation'})</span>
            </span>
          </div>
        )}
        <div style={{ whiteSpace: 'pre-wrap', lineHeight: 1.65, fontSize: '14.5px', color: '#f0f7ff' }}>{toText(data.message)}</div>
      </div>
    )
  }

  const mr = (data.migration_readiness && typeof data.migration_readiness === 'object') ? data.migration_readiness : {}
  const metrics = (data.metrics && typeof data.metrics === 'object') ? data.metrics : {}
  const mappings = (Array.isArray(data.field_mappings) ? data.field_mappings : []).filter(m => m && typeof m === 'object')
  const exceptions = (Array.isArray(data.exceptions) ? data.exceptions : []).filter(Boolean)
  const payload = data.target_payload || {}
  const checklist = Array.isArray(data.checklist) ? data.checklist : []

  // Plain computation (not a hook): this runs after conditional early returns above.
  const computedFallbackScore = (() => {
    let penalty = 0
    for (const ex of exceptions) {
      const sev = String(ex?.severity || '').toLowerCase()
      if (sev === 'critical') penalty += 16
      else if (sev === 'medium') penalty += 9
      else penalty += 4
    }
    for (const mp of mappings) {
      const st = String(mp?.status || '').toUpperCase()
      if (st === 'TRANSFORM_NEEDED' || st === 'TRANSFORM') penalty += 3
      else if (st === 'UNMAPPED') penalty += 10
    }
    return Math.max(0, Math.min(100, 100 - penalty))
  })()
  const score = typeof mr.score === 'number' ? mr.score : computedFallbackScore
  const status = typeof mr.status === 'string' && mr.status ? mr.status : (score >= 85 ? 'READY_TO_MIGRATE' : score < 50 ? 'SCHEMA_CONFLICTS' : 'TRANSFORMS_REQUIRED')

  const statusConfig = {
    READY_TO_MIGRATE: {
      label: 'READY TO MIGRATE',
      icon: '✓',
      badgeClass: 'statusReady',
      color: '#078cff'
    },
    TRANSFORMS_REQUIRED: {
      label: 'TRANSFORMS REQUIRED',
      icon: '⚡',
      badgeClass: 'statusWarn',
      color: '#facc15'
    },
    SCHEMA_CONFLICTS: {
      label: 'SCHEMA CONFLICTS',
      icon: '⛔',
      badgeClass: 'statusDanger',
      color: '#ff5c5c'
    }
  }[status] || {
    label: 'SCHEMA INSPECTED',
    icon: 'ℹ',
    badgeClass: 'statusWarn',
    color: '#078cff'
  }

  function handleCopyPayload() {
    const text = JSON.stringify(payload, null, 2)
    navigator.clipboard.writeText(text).then(() => {
      setCopiedPayload(true)
      setTimeout(() => setCopiedPayload(false), 2000)
    })
  }

  return (
    <div className="bridgeResultCard">
      {/* 0. GUARDRAILS STATUS BAR & TOP-RIGHT TRACE ID */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: '12px',
          marginBottom: '14px',
          width: '100%'
        }}
      >
        <span
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            padding: '4px 12px',
            borderRadius: '999px',
            fontSize: '11.5px',
            fontWeight: 700,
            background: guardrails?.status === 'BLOCKED'
              ? 'rgba(239, 68, 68, 0.22)'
              : guardrails?.status === 'REDACTED'
              ? 'rgba(52, 211, 153, 0.16)'
              : 'rgba(52, 211, 153, 0.16)',
            color: guardrails?.status === 'BLOCKED'
              ? '#f87171'
              : guardrails?.status === 'REDACTED'
              ? '#34d399'
              : '#34d399',
            border: guardrails?.status === 'BLOCKED'
              ? '1px solid rgba(239, 68, 68, 0.65)'
              : guardrails?.risk_flags?.length > 0
              ? '1px solid rgba(251, 191, 36, 0.55)'
              : guardrails?.status === 'REDACTED'
              ? '1px solid rgba(52, 211, 153, 0.45)'
              : '1px solid rgba(52, 211, 153, 0.45)',
            ...(guardrails?.risk_flags?.length > 0 && guardrails?.status !== 'BLOCKED'
              ? { color: '#fbbf24', background: 'rgba(251, 191, 36, 0.1)', cursor: 'pointer', whiteSpace: 'nowrap' }
              : {})
          }}
          title={guardrails?.risk_flags?.length > 0 ? 'Click to view flag details' : undefined}
          onClick={() => guardrails?.risk_flags?.length > 0 && setShowRiskFlags(v => !v)}
        >
          <span>🛡️</span>
          <span>
            {guardrails?.status === 'BLOCKED'
              ? `Blocked: ${guardrails.triggered_rule || guardrails.rejection_reason || 'Policy Violation'}`
              : guardrails?.risk_flags?.length > 0
              ? `Review Needed (${guardrails.risk_flags.length} ${guardrails.risk_flags.length === 1 ? 'Flag' : 'Flags'}) ${showRiskFlags ? '▲' : '▼'}`
              : guardrails?.status === 'REDACTED'
              ? `${guardrails.redacted_count || 1} Secret(s) Sanitized`
              : 'Verification: Passed'}
          </span>
        </span>

        {traceId && (
          <span
            style={{
              fontSize: '11px',
              fontFamily: 'ui-monospace, "JetBrains Mono", Menlo, Consolas, monospace',
              fontWeight: 600,
              color: '#38bdf8',
              letterSpacing: '0.6px',
              padding: '3px 9px',
              borderRadius: '6px',
              background: 'rgba(7, 140, 255, 0.08)',
              border: '1px solid rgba(7, 140, 255, 0.24)',
              marginLeft: 'auto',
              flexShrink: 0
            }}
            title="Verification Trace Code"
          >
            {traceId}
          </span>
        )}
      </div>

      {showRiskFlags && guardrails?.risk_flags?.length > 0 && (
        <div style={{ margin: '0 0 12px', padding: '10px 14px', borderRadius: '10px', background: 'rgba(15, 23, 42, 0.85)', border: '1px solid rgba(251, 191, 36, 0.4)', fontSize: '12px', color: '#e2e8f0' }}>
          <div style={{ fontWeight: 700, color: '#fbbf24', marginBottom: '6px' }}>Human Review Flags ({guardrails.risk_flags.length})</div>
          <ul style={{ margin: 0, paddingLeft: '18px', display: 'grid', gap: '5px' }}>
            {guardrails.risk_flags.map((rf, idx) => (
              <li key={idx}>
                <strong style={{ color: '#fde68a' }}>{toText(rf?.flag_code)}</strong>{rf?.severity ? ` [${toText(rf.severity)}]` : ''}: {toText(rf?.description)}
                {rf?.evidence ? <div style={{ fontSize: '11px', color: '#94a3b8', marginTop: '2px' }}>Evidence: {toText(rf.evidence)}</div> : null}
              </li>
            ))}
          </ul>
        </div>
      )}


      {/* Header: Migration Readiness & Score */}
      <div className="bridgeScoreHeader">
        <div className="bridgeScoreBadgeWrap">
          <span className={`bridgeStatusBadge ${statusConfig.badgeClass}`}>
            <span className="badgeDot" />
            {statusConfig.icon} {statusConfig.label}
          </span>
          <div className="bridgeScoreNumberWrap">
            <span className="bridgeScoreNumber" style={{ color: statusConfig.color }}>{score}</span>
            <span className="bridgeScoreMax">/ 100</span>
          </div>
        </div>

        <div className="bridgeScoreBarBg">
          <div
            className="bridgeScoreBarFill"
            style={{
              width: `${Math.min(100, Math.max(0, score))}%`,
              backgroundColor: statusConfig.color
            }}
          />
        </div>

        {mr.summary && (
          <p className="bridgeSummaryText">{toText(mr.summary)}</p>
        )}
      </div>

      {/* Sleek Findings Ribbon (Zero bulky boxes!) */}
      <div className="bridgeMetricsStrip">
        <div className="bridgeMetricPill">
          <div className="bridgeMetricLeft">
            <span className="metricDot map" />
            <span className="metricLabel">Mapped Fields</span>
          </div>
          <b className="metricCount map">
            {toText(metrics.mapped_fields_count) || mappings.length || 0}
          </b>
        </div>

        <div className="bridgeMetricPill">
          <div className="bridgeMetricLeft">
            <span className="metricDot trans" />
            <span className="metricLabel">Transforms</span>
          </div>
          <b className={`metricCount ${metrics.transforms_needed_count > 0 ? 'trans' : 'zero'}`}>
            {toText(metrics.transforms_needed_count) || 0}
          </b>
        </div>

        <div className="bridgeMetricPill">
          <div className="bridgeMetricLeft">
            <span className="metricDot exc" />
            <span className="metricLabel">Exceptions</span>
          </div>
          <b className={`metricCount ${exceptions.length > 0 ? 'exc' : 'zero'}`}>
            {exceptions.length}
          </b>
        </div>

        <div className="bridgeMetricPill targetPill">
          <div className="bridgeMetricLeft">
            <span className="metricDot tgt" />
            <span className="metricLabel">Target CMS</span>
          </div>
          <b className="metricText">
            {toText(metrics.target_system) ? toText(metrics.target_system).replace(/\(([^)]+)\)/g, (_, inner) => `(${inner.split('/')[0].trim()})`).split('/')[0].trim() : 'Headless CMS'}
          </b>
        </div>
      </div>

      {/* Navigation Tabs */}
      <div className="bridgeTabs">
        <button
          type="button"
          className={`bridgeTabBtn ${activeTab === 'mappings' ? 'active' : ''}`}
          onClick={() => setActiveTab('mappings')}
        >
          Schema Mapping ({mappings.length})
        </button>
        <button
          type="button"
          className={`bridgeTabBtn ${activeTab === 'payload' ? 'active' : ''}`}
          onClick={() => setActiveTab('payload')}
        >
          Target Payload (JSON)
        </button>
        {exceptions.length > 0 && (
          <button
            type="button"
            className={`bridgeTabBtn ${activeTab === 'exceptions' ? 'active' : ''}`}
            onClick={() => setActiveTab('exceptions')}
          >
            Exceptions ({exceptions.length})
          </button>
        )}
      </div>

      {/* TAB 1: FIELD MAPPINGS */}
      {activeTab === 'mappings' && (
        <div className="bridgeSection">
          <div className="bridgeMappingsList">
            {mappings.map((m, idx) => (
              <div key={idx} className="bridgeMapCard">
                <div className="bridgeMapRoute">
                  <div className="bridgeFieldCol source">
                    <span className="bridgeColTag">SOURCE</span>
                    <b className="bridgeFieldName">{toText(m.source_field)}</b>
                    <span className="bridgeTypeTag">{toText(m.source_type, 'string')}</span>
                  </div>

                  <div className="bridgeArrowCol">
                    <span className="bridgeTransformPill">
                      {toText(m.transform_rule, 'Direct Map')}
                    </span>
                    <span className="bridgeArrow">➔</span>
                  </div>

                  <div className="bridgeFieldCol target">
                    <span className="bridgeColTag tgt">TARGET</span>
                    <b className="bridgeFieldName tgt">{toText(m.target_field)}</b>
                    <span className="bridgeTypeTag tgt">{toText(m.target_type, 'Symbol')}</span>
                  </div>
                </div>

                {m.sample_value && (
                  <div className="bridgeSampleBox">
                    <small>SAMPLE CONVERSION:</small>
                    <p>"{toText(m.sample_value)}"</p>
                  </div>
                )}

                {m.notes && (
                  <div className="bridgeNotes">
                    <strong>Rule:</strong> {toText(m.notes)}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* TAB 2: TARGET PAYLOAD JSON */}
      {activeTab === 'payload' && (
        <div className="bridgeSection">
          <div className="bridgePayloadBox">
            <div className="bridgePayloadHead">
              <span>HEADLESS CMS JSON PAYLOAD:</span>
              <button
                type="button"
                className="bridgeCopyBtn"
                onClick={handleCopyPayload}
              >
                {copiedPayload ? '✓ Copied' : 'Copy Payload 📋'}
              </button>
            </div>
            <pre className="bridgePayloadCode">
              {JSON.stringify(payload, null, 2)}
            </pre>
          </div>
        </div>
      )}

      {/* TAB 3: EXCEPTIONS */}
      {activeTab === 'exceptions' && (
        <div className="bridgeSection">
          <div className="bridgeExceptionsList">
            {exceptions.map((exc, idx) => (
              <div key={toText(exc?.id) || idx} className="bridgeExceptionCard">
                <div className="bridgeExceptionHead">
                  <span className={`bridgeSevPill sev-${toText(exc?.severity, 'WARNING').toLowerCase()}`}>
                    {toText(exc?.severity, 'WARNING')}
                  </span>
                  <b className="bridgeExcField">{toText(exc?.field)}</b>
                </div>
                <p className="bridgeExcIssue">
                  <strong>Issue:</strong>{' '}
                  {typeof exc === 'string'
                    ? exc
                    : toText(exc.issue || exc.description || exc.message || exc.detail || exc.reason || exc.title, 'Schema transformation issue detected.')}
                </p>
                {(exc?.risk || exc?.impact) && (
                  <p className="bridgeExcRisk"><strong>Risk:</strong> {toText(exc.risk || exc.impact)}</p>
                )}
                {(exc?.suggested_action || exc?.remediation || exc?.action) && (
                  <div className="bridgeExcAction">
                    <strong>Action:</strong> {toText(exc.suggested_action || exc.remediation || exc.action)}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Checklist */}
      {checklist.length > 0 && (
        <div className="bridgeCardBox">
          <b className="bridgeCardBoxTitle">⚡ Pre-Migration Checklist</b>
          <ul className="bridgeList">
            {checklist.map((c, i) => (
              <li key={i}>{toText(c)}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}


export default function BridgeResultCard(props) {
  const g = props?.guardrails || props?.data?.guardrails || props?.data?.guardrail_details?.guardrails;
  if (props?.data?.rejected || props?.data?.rejection_details || props?.data?.guardrail_status === 'BLOCKED' || props?.data?.guardrail_details?.blocked || g?.status === 'BLOCKED') {
    return (
      <ResultErrorBoundary data={props?.data}>
        <GuardrailAlertCard data={props?.data} guardrails={g} />
      </ResultErrorBoundary>
    );
  }
  return (
    <ResultErrorBoundary data={props?.data}>
      <_InnerBridgeResultCard {...props} />
    </ResultErrorBoundary>
  );
}
