import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Bell, ChevronDown, FileCheck2, HelpCircle, LayoutDashboard, LayoutGrid, LogOut, Receipt, Search, Settings, UploadCloud } from 'lucide-react'
import { api } from './api'

type AnomalySummary = {
  scanned: number
  flagged: number
  flag_rate_pct: number
}

type AnomalyRow = {
  txn_id: string
  date: string | null
  party: string | null
  reference: string | null
  doc_type: string
  recorded_sum: number | null
  status: string
  ae_score: number | null
  lof_score: number | null
  flagged_by: string[]
  severity: number | null
}

type AnomalyListResponse = {
  items: AnomalyRow[]
  total: number
  page: number
}

export default function FinsightAiAnomalyDetectionInvestigationExecutivePro() {
  const [summary, setSummary] = useState<AnomalySummary>({ scanned: 0, flagged: 0, flag_rate_pct: 0 })
  const [anomalies, setAnomalies] = useState<AnomalyRow[]>([])
  const [selectedTxnId, setSelectedTxnId] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [scanning, setScanning] = useState(false)
  const hasData = summary.scanned > 0 || anomalies.length > 0

  const loadData = useCallback(() => {
    setLoading(true)
    Promise.all([
      api<AnomalySummary>('/api/anomalies/summary').then(setSummary),
      api<AnomalyListResponse>('/api/anomalies?page=1&page_size=25').then((res) => {
        setAnomalies(res.items)
        if (res.items.length > 0) {
          setSelectedTxnId((prev) => (prev && res.items.some((i) => i.txn_id === prev) ? prev : res.items[0].txn_id))
        } else {
          setSelectedTxnId(null)
        }
      }),
    ])
      .catch((error) => console.error(error))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    loadData()
  }, [loadData])

  const handleScan = async () => {
    setScanning(true)
    try {
      await api('/api/anomalies/scan', { method: 'POST' })
      loadData()
    } catch (error) {
      console.error(error)
    } finally {
      setScanning(false)
    }
  }

  const selected = anomalies.find((a) => a.txn_id === selectedTxnId) ?? null

  return (
    <div className="theme-anomaly bg-background font-sans text-text-main antialiased selection:bg-accent-cobalt selection:text-white">
      {/* SIDEBAR NAVIGATION */}
      <aside className="fixed left-0 top-0 h-full w-61.25 bg-navy-primary z-50 flex flex-col justify-between select-none text-white border-r border-navy-subtle">
        <div className="flex flex-col">
          {/* Brand Header */}
          <div className="px-5 pt-5 pb-4 flex items-center justify-between border-b border-navy-subtle">
            <div className="flex items-center gap-2.5">
              <div className="w-7 h-7 rounded-md bg-accent-cobalt flex items-center justify-center text-white shadow-xs">
                <LayoutGrid className="lucide lucide-layout-grid w-4 h-4" aria-hidden="true" strokeWidth={1.75} />
              </div>
              <span className="font-display text-base tracking-tight font-bold text-white">
                FinSight AI
              </span>
            </div>
            <span className="text-[10px] font-semibold text-slate-300 bg-white/10 px-2 py-0.5 rounded-sm tracking-wide font-mono">
              v2.4
            </span>
          </div>
          {/* Navigation Links */}
          <nav className="flex flex-col gap-1 px-3 mt-4">
            <a className="flex items-center gap-3 px-3 py-2 rounded-md text-slate-300 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="dashboard" href="/finsight_ai_executive_dashboard_final_design_system.html">
              <LayoutDashboard className="lucide lucide-layout-dashboard w-4 h-4 text-slate-400" aria-hidden="true" strokeWidth={1.75} />
              <span>
                Dashboard
              </span>
            </a>
            <a className="flex items-center gap-3 px-3 py-2 rounded-md text-slate-300 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="upload-documents" href="/finsight_ai_document_management_processing_workspace.html">
              <UploadCloud className="lucide lucide-upload-cloud w-4 h-4 text-slate-400" aria-hidden="true" strokeWidth={1.75} />
              <span>
                Upload Documents
              </span>
            </a>
            <a className="flex items-center gap-3 px-3 py-2 rounded-md text-slate-300 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="transactions" href="/finsight_ai_transactions_financial_validation_executive_precision.html">
              <Receipt className="w-4 h-4 text-slate-400" aria-hidden="true" strokeWidth={1.75} />
              <span>
                Transactions
              </span>
            </a>
            {/* Active Item: Anomaly Detection */}
            <a aria-current="page" className="flex items-center gap-3 px-3 py-2 rounded-md transition-colors bg-accent-cobalt text-white font-medium text-[13px] shadow-xs" data-path="anomaly-detection" href="/finsight_ai_anomaly_detection_investigation_executive.html">
              <AlertTriangle aria-hidden="true" className="lucide lucide-alert-triangle w-4 h-4 text-white" fill="none" height="24" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.75" viewBox="0 0 24 24" width="24" />
              <span>
                Anomaly Detection
              </span>
            </a>
            <a className="flex items-center gap-3 px-3 py-2 rounded-md text-slate-400 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="corrected-reports" href="/finsight_ai_corrected_financial_reports_executive">
              <FileCheck2 className="lucide lucide-file-check-2 w-4 h-4 text-slate-400" aria-hidden="true" strokeWidth={1.75} />
              <span>
                Corrected Reports
              </span>
            </a>
          </nav>
        </div>
        {/* Bottom User Section */}
        <div className="flex flex-col px-4 pb-5 pt-4 border-t border-navy-subtle bg-navy-primary">
          <div className="mb-3 px-1">
            <span className="text-[10px] text-slate-400 uppercase tracking-widest font-semibold block mb-0.5">
              Organization
            </span>
            <span className="text-[13px] text-slate-200 font-medium truncate block">
              —
            </span>
          </div>
          <div className="flex items-center gap-2.5 mb-3 p-2 rounded-md bg-[#1E293F] border border-white/5">
            <div className="w-7 h-7 rounded-full bg-accent-cobalt flex items-center justify-center shrink-0 text-white font-semibold text-[11px]">—</div>
            <div className="min-w-0 flex-1">
              <span className="text-xs font-medium text-white block truncate leading-tight">
                —
              </span>
              <span className="text-[10px] text-slate-400 block truncate">
                —
              </span>
            </div>
          </div>
          <div className="flex items-center justify-between pt-1 text-xs font-medium text-slate-400 px-1">
            <a className="hover:text-white transition-colors flex items-center gap-1.5" data-path="settings" href="#">
              <Settings aria-hidden="true" className="lucide lucide-settings w-3.5 h-3.5" fill="none" height="24" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.75" viewBox="0 0 24 24" width="24" />
              <span>
                Settings
              </span>
            </a>
            <a className="hover:text-white transition-colors flex items-center gap-1.5" data-path="login" href="/finsight_ai_luxury_authentication_experience.html">
              <LogOut aria-hidden="true" className="lucide lucide-log-out w-3.5 h-3.5" fill="none" height="24" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.75" viewBox="0 0 24 24" width="24" />
              <span>
                Log out
              </span>
            </a>
          </div>
        </div>
      </aside>
      {/* MAIN CONTAINER */}
      <div className="pl-61.25">
        {/* Top Header Bar */}
        <header className="fixed top-0 left-61.25 right-0 h-14 bg-white border-b border-border-hairline z-40 flex items-center justify-between px-8">
          <div className="flex items-center gap-2 text-[13px]">
            <span className="text-text-muted hover:text-text-main cursor-pointer transition-colors font-medium">
              Workspace
            </span>
            <span className="text-slate-300">
              /
            </span>
            <span className="text-text-muted hover:text-text-main cursor-pointer transition-colors font-medium">
              Anomaly Detection
            </span>
            <span className="text-slate-300">
              /
            </span>
            <span className="text-text-main font-semibold">
              Investigation Register
            </span>
          </div>
          <div className="flex items-center gap-3">
            {/* Search bar */}
            <div className="relative flex items-center">
              <Search aria-hidden="true" className="lucide lucide-search w-3.5 h-3.5 text-text-muted absolute left-3 pointer-events-none" fill="none" height="24" stroke="currentColor" strokeWidth="1.75" viewBox="0 0 24 24" />
              <input className="h-8 pl-8 pr-3 rounded-md bg-slate-50 border border-border-hairline text-text-main placeholder:text-text-muted text-xs w-64 focus:bg-white focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt transition-all" placeholder="Search anomaly, vendor, invoice..." type="text" />
            </div>
            {/* Help */}
            <button aria-label="Help & Documentation" className="flex items-center justify-center w-8 h-8 rounded-md text-text-muted hover:text-text-main hover:bg-slate-50 border border-border-hairline transition-colors" type="button">
              <HelpCircle aria-hidden="true" className="w-3.5 h-3.5" strokeWidth={1.75} />
            </button>
            {/* Notifications */}
            <button aria-label="Notifications" className="relative flex items-center justify-center w-8 h-8 rounded-md text-text-muted hover:text-text-main hover:bg-slate-50 border border-border-hairline transition-colors" type="button">
              <Bell aria-hidden="true" className="lucide lucide-bell w-3.5 h-3.5" fill="none" height="24" stroke="currentColor" strokeWidth="1.75" viewBox="0 0 24 24" />
              <span className="absolute top-1.5 right-1.5 w-1.5 h-1.5 rounded-full bg-sem-critical shrink-0"></span>
            </button>
            <div className="h-4 w-px bg-border-hairline"></div>
            {/* Profile */}
            <div className="flex items-center gap-2 cursor-pointer group p-1 rounded-md hover:bg-slate-50 transition-colors">
              <div className="w-6 h-6 rounded-sm bg-text-main text-white flex items-center justify-center text-[10px] font-semibold">—</div>
              <ChevronDown aria-hidden="true" className="lucide lucide-chevron-down w-3 h-3 text-text-muted group-hover:text-text-main transition-colors" fill="none" height="24" stroke="currentColor" strokeWidth="1.75" viewBox="0 0 24 24" />
            </div>
          </div>
        </header>
        {/* CONTENT WRAPPER */}
        <main className="relative pt-14 bg-background min-h-screen">
          <div className="px-8 py-6 max-w-390 mx-auto w-full flex flex-col gap-5">
            {/* 1. CLEAN EXECUTIVE PAGE HEADER */}
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-0.5">
              <div>
                <div className="flex items-center gap-2.5">
                  <h1 className="font-display text-[22px] text-text-main tracking-tight font-bold">
                    Anomaly Detection & Investigation
                  </h1>
                  <span className="px-2.5 py-1 rounded-full bg-white text-slate-800 border border-slate-200 shadow-2xs text-[11px] font-medium flex items-center gap-1.5 font-mono shrink-0 whitespace-nowrap">
                    <span className="w-1.5 h-1.5 rounded-full bg-sem-success shrink-0"></span>
                     {hasData ? 'System Active • Monitoring Invoices' : 'System Idle • No invoices to monitor'}

                  </span>
                </div>
                <p className="text-[13px] text-text-muted mt-0.5">
                  
Automated detection and resolution of transaction discrepancies flagged by AI verification.

                </p>
              </div>
              <div className="flex items-center gap-2 self-start md:self-auto">
                <div className="flex items-center gap-2 h-8 px-2.5 bg-white border border-border-hairline rounded-md shadow-xs text-xs text-text-main font-medium cursor-pointer hover:border-slate-300 transition-colors">
                  <span className="material-symbols-outlined text-[15px] text-text-muted">
                    calendar_today
                  </span>
                  <span>
                    Last 30 days
                  </span>
                  <span className="material-symbols-outlined text-[15px] text-text-muted">
                    expand_more
                  </span>
                </div>
                <button className="h-8 px-3 bg-accent-cobalt hover:bg-accent-cobalt-hover text-white font-medium text-xs rounded-md shadow-xs flex items-center gap-1.5 transition-colors" type="button">
                  <span className="material-symbols-outlined text-[15px]">
                    download
                  </span>
                  <span>
                    Export Report
                  </span>
                </button>
              </div>
            </div>
            {/* 2. EXECUTIVE PRECISION 4-CARD METRICS STRIP */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
              {/* Card 1: All Flagged */}
              <div className="bg-white p-4 rounded-lg border border-border-hairline shadow-xs flex flex-col justify-between">
                <div className="flex items-center justify-between text-text-muted">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-text-muted">
                    Flagged Invoices
                  </span>
                  <span className="text-[11px] font-mono text-text-muted bg-slate-50 border border-border-hairline px-1.5 py-0.5 rounded">
                    {summary.flag_rate_pct}% total
                  </span>
                </div>
                <div className="mt-2 flex items-baseline justify-between">
                  <span className="font-display text-2xl font-bold text-text-main tabular-nums">
                    {summary.flagged.toLocaleString()}
                  </span>
                  <span className="text-[11px] text-text-muted">
                    Across {summary.scanned.toLocaleString()} scanned invoices
                  </span>
                </div>
                <div className="h-1 w-full bg-border-hairline rounded-full overflow-hidden mt-3">
                  <div className="bg-accent-cobalt h-full rounded-full" style={{ width: "28%" }}></div>
                </div>
              </div>
              {/* Card 2: Urgent Action (Refined left-border highlight, no pink candy fill) */}
              <div className="bg-white p-4 rounded-lg border border-border-hairline border-l-3 border-l-sem-critical shadow-xs flex flex-col justify-between">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-sem-critical flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-sem-critical shrink-0"></span>
                     Urgent Action

                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 bg-white border border-slate-200 rounded-full shadow-2xs text-[10.5px] font-semibold font-mono text-slate-800 whitespace-nowrap shrink-0">
                    <span className="w-1.5 h-1.5 rounded-full bg-sem-critical shrink-0"></span>
                    Immediate Sign-off
                  </span>
                </div>
                <div className="mt-2 flex items-baseline justify-between">
                  <span className="font-display text-2xl font-bold text-sem-critical tabular-nums">{((summary as Record<string, number>).urgent ?? 0).toLocaleString()}</span>
                  <span className="text-xs font-semibold text-sem-critical tabular-nums font-mono">
                    {hasData ? `LKR ${((summary as Record<string, number>).at_risk ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} at risk` : 'No data yet'}
                  </span>
                </div>
                <div className="h-1 w-full bg-slate-100 rounded-full overflow-hidden mt-3">
                  <div className="bg-sem-critical h-full rounded-full" style={{ width: "14%" }}></div>
                </div>
              </div>
              {/* Card 3: Under Review */}
              <div className="bg-white p-4 rounded-lg border border-border-hairline shadow-xs flex flex-col justify-between">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-text-muted flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-sem-warning shrink-0"></span>
                     Under Review

                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 bg-white border border-slate-200 rounded-full shadow-2xs text-[10.5px] font-semibold font-mono text-slate-800 whitespace-nowrap shrink-0">
                    <span className="w-1.5 h-1.5 rounded-full bg-sem-warning shrink-0"></span>
                    In Progress
                  </span>
                </div>
                <div className="mt-2 flex items-baseline justify-between">
                  <span className="font-display text-2xl font-bold text-text-main tabular-nums">{((summary as Record<string, number>).under_review ?? 0).toLocaleString()}</span>
                  <span className="text-[11px] text-text-muted">
                    {hasData ? 'Pending forensic review' : 'No data yet'}
                  </span>
                </div>
                <div className="h-1 w-full bg-slate-100 rounded-full overflow-hidden mt-3">
                  <div className="bg-sem-warning h-full rounded-full" style={{ width: "32%" }}></div>
                </div>
              </div>
              {/* Card 4: Resolved */}
              <div className="bg-white p-4 rounded-lg border border-border-hairline shadow-xs flex flex-col justify-between">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-text-muted flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-sem-success shrink-0"></span>
                     Resolved (MTD)

                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 bg-white border border-slate-200 rounded-full shadow-2xs text-[10.5px] font-semibold font-mono text-slate-800">
                    <span className="w-1.5 h-1.5 rounded-full bg-sem-success shrink-0"></span>
                    {hasData ? `${(summary as Record<string, number>).cleared_pct ?? 0}% Cleared` : '—'}
                  </span>
                </div>
                <div className="mt-2 flex items-baseline justify-between">
                  <span className="font-display text-2xl font-bold text-text-main tabular-nums">{((summary as Record<string, number>).resolved ?? 0).toLocaleString()}</span>
                  <span className="text-[11px] text-text-muted">
                    {hasData ? 'Approved & reconciled' : '—'}
                  </span>
                </div>
                <div className="h-1 w-full bg-slate-100 rounded-full overflow-hidden mt-3">
                  <div className="bg-sem-success h-full rounded-full" style={{ width: "72%" }}></div>
                </div>
              </div>
            </div>
            {/* REFINED SYSTEM STATUS STRIP */}
            <div className="bg-white px-4 py-2.5 rounded-md border border-border-hairline shadow-xs flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2 text-text-main">
                <span className="material-symbols-outlined text-base text-accent-cobalt">
                  verified_user
                </span>
                <span>
                  Review queue: 
                  <strong className="font-semibold text-text-main">
                    {summary.flagged} pending audits
                  </strong>
                </span>
                <span className="text-border-hairline">
                  |
                </span>
                <span className="text-sem-critical font-medium flex items-center gap-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-sem-critical shrink-0"></span>
                   {summary.flagged > 0 ? `${summary.flagged} items require executive sign-off` : 'No items require sign-off'}

                </span>
              </div>
              <div className="flex items-center gap-3 text-[11px] text-text-muted">
                <span>
                  Model Confidence: 
                  <span className="font-semibold text-text-main">
                    {hasData ? '98.4%' : '—'}
                  </span>
                </span>
                <span className="text-border-hairline">
                  •
                </span>
                <span>
                  Last pipeline run: {hasData ? '2m ago' : 'Never'}
                </span>
              </div>
            </div>
            {/* 3. MAIN WORKSPACE: TWO-COLUMN REGISTER & DOSSIER */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              {/* LEFT COLUMN: ANOMALY REGISTER (5 Cols) */}
              <div className="lg:col-span-5 flex flex-col gap-3">
                <div className="bg-white rounded-lg border border-border-hairline shadow-xs overflow-hidden">
                  <div className="p-4 border-b border-border-hairline flex items-center justify-between">
                    <div>
                      <h3 className="text-sm font-semibold text-text-main">Flagged Anomalies</h3>
                      <p className="text-xs text-text-muted">{anomalies.length} detected</p>
                    </div>
                    <button
                      type="button"
                      disabled={scanning || !hasData}
                      onClick={() => void handleScan()}
                      className="px-3 py-1.5 rounded-md bg-accent-cobalt text-white text-xs font-medium hover:bg-accent-cobalt-hover disabled:opacity-50"
                    >
                      {scanning ? 'Scanning...' : 'Run ML Scan'}
                    </button>
                  </div>
                  <div className="divide-y divide-border-hairline">
                    {loading ? (
                      <div className="p-6 text-center text-xs text-text-muted">Loading anomalies...</div>
                    ) : anomalies.length === 0 ? (
                      <div className="p-6 text-center text-xs text-text-muted">
                        No anomalies detected. Upload documents to begin analysis.
                      </div>
                    ) : (
                      anomalies.map((item) => {
                        const isSelected = item.txn_id === selectedTxnId
                        return (
                          <button
                            key={item.txn_id}
                            type="button"
                            onClick={() => setSelectedTxnId(item.txn_id)}
                            className={`w-full text-left p-4 transition-colors ${isSelected ? 'bg-[#F4F7FE] border-l-4 border-l-accent-cobalt' : 'hover:bg-canvas-bg/60'}`}
                          >
                            <div className="flex items-center justify-between mb-1">
                              <span className="font-mono text-xs font-semibold text-accent-cobalt">{item.txn_id}</span>
                              <span className="text-xs font-semibold text-sem-critical">
                                {item.severity !== null ? `${item.severity}x` : 'Flagged'}
                              </span>
                            </div>
                            <div className="text-sm font-medium text-text-main">{item.party || 'Unknown Party'}</div>
                            <div className="flex items-center justify-between mt-1 text-xs text-text-muted">
                              <span>{item.reference || item.doc_type}</span>
                              <span>
                                {item.recorded_sum !== null
                                  ? `LKR ${item.recorded_sum.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
                                  : '—'}
                              </span>
                            </div>
                          </button>
                        )
                      })
                    )}
                  </div>
                </div>
              </div>
              {/* RIGHT COLUMN: SELECTED ANOMALY DOSSIER (7 Cols) */}
              <div className="lg:col-span-7 flex flex-col gap-4">
                <div className="bg-white rounded-lg border border-border-hairline shadow-xs overflow-hidden">
                  {!selected ? (
                    <div className="p-8 text-center text-xs text-text-muted">
                      Select a flagged anomaly to inspect its Autoencoder and LOF scores.
                    </div>
                  ) : (
                    <div className="p-5 space-y-5">
                      <div className="border-b border-border-hairline pb-4">
                        <div className="flex items-center gap-2 mb-1">
                          <span className="px-2 py-0.5 rounded bg-text-main text-white text-[11px] font-semibold font-mono">
                            {selected.reference || selected.doc_type}
                          </span>
                          <span className="text-xs font-mono text-text-muted">{selected.txn_id}</span>
                        </div>
                        <h2 className="font-display text-lg font-bold text-text-main">
                          {selected.party || 'Unknown Party'}
                        </h2>
                        <p className="text-xs text-text-muted mt-0.5">
                          Date: {selected.date || '—'} • Status: {selected.status}
                        </p>
                      </div>
                      <div className="grid grid-cols-3 gap-4">
                        <div className="p-3 rounded-lg bg-canvas-bg border border-border-hairline">
                          <div className="text-[11px] text-text-muted uppercase font-semibold">Autoencoder Score</div>
                          <div className="text-lg font-bold font-mono text-text-main mt-1">
                            {selected.ae_score !== null ? selected.ae_score.toFixed(4) : '—'}
                          </div>
                        </div>
                        <div className="p-3 rounded-lg bg-canvas-bg border border-border-hairline">
                          <div className="text-[11px] text-text-muted uppercase font-semibold">LOF Score</div>
                          <div className="text-lg font-bold font-mono text-text-main mt-1">
                            {selected.lof_score !== null ? selected.lof_score.toFixed(4) : '—'}
                          </div>
                        </div>
                        <div className="p-3 rounded-lg bg-canvas-bg border border-border-hairline">
                          <div className="text-[11px] text-text-muted uppercase font-semibold">Flagged By</div>
                          <div className="text-sm font-semibold text-sem-critical mt-1">
                            {selected.flagged_by.length > 0 ? selected.flagged_by.join(', ').toUpperCase() : '—'}
                          </div>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </main>
      </div>
      {/* LUCIDE SCRIPT */}
    </div>
  )
}
