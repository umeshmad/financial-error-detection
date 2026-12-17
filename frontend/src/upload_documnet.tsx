import { useEffect, useState, type MouseEvent } from 'react'
import { api, getCurrentUser } from './api'

type TelemetryStep = {
  label: string
  timestamp: string
  duration_seconds: number | null
}

type UploadResult = {
  filename: string
  status: string
  document_type?: string
  txn_id?: string
  error?: string
  telemetry?: {
    total_seconds: number
    steps: TelemetryStep[]
  }
}

export default function FinsightAiDocumentManagementProcessingWorkspace() {
  const [uploadResults, setUploadResults] = useState<UploadResult[]>([])
  const [uploadError, setUploadError] = useState('')
  const [uploading, setUploading] = useState(false)
  const [selectedDoc, setSelectedDoc] = useState<UploadResult | null>(null)
  const [previewUrls, setPreviewUrls] = useState<Record<string, string>>({})
  const [selectedTxn, setSelectedTxn] = useState<{
    txn_id?: string
    reference?: string | null
    party?: string | null
    date?: string | null
    doc_type?: string
    recorded_sum?: number | null
    status?: string
    anomaly?: boolean
    anomaly_score?: number | null
    document?: { id?: number; file?: string; read_method?: string }
    problems?: Array<{ code?: string; message?: string }>
    extracted?: {
      subtotal?: number | null
      tax?: number | null
      items?: Array<{ description?: string | null; name?: string | null; item?: string | null; qty?: number | null; unit_price?: number | null; amount?: number | null }>
      line_items?: Array<{ description?: string | null; name?: string | null; item?: string | null; qty?: number | null; unit_price?: number | null; amount?: number | null }>
    } | null
  } | null>(null)
  const [docTypeOverride, setDocTypeOverride] = useState<string>('')
  const hasDocuments = uploadResults.length > 0
  const currentUser = getCurrentUser()

  async function uploadFiles(files: FileList) {
    if (!files.length) return
    const form = new FormData()
    const nextUrls: Record<string, string> = {}
    Array.from(files).forEach((file) => {
      form.append('files', file)
      nextUrls[file.name] = URL.createObjectURL(file)
    })
    setPreviewUrls((prev) => ({ ...prev, ...nextUrls }))
    const selectedType = (document.getElementById('default-classification') as HTMLSelectElement | null)?.value
    if (selectedType && selectedType !== 'auto') form.append('document_type', selectedType)

    setUploading(true)
    setUploadError('')
    try {
      const results = await api<UploadResult[]>('/api/documents/upload', { method: 'POST', body: form })
      setUploadResults(results)
      if (results.length > 0) setSelectedDoc(results[0])
    } catch (error) {
      setUploadError(error instanceof Error ? error.message : 'Upload failed')
    } finally {
      setUploading(false)
    }
  }

  useEffect(() => {
    if (!selectedDoc?.txn_id) {
      setSelectedTxn(null)
      return
    }
    api<typeof selectedTxn>(`/api/transactions/${selectedDoc.txn_id}`)
      .then((data) => {
        setSelectedTxn(data)
        setDocTypeOverride(data?.doc_type ?? selectedDoc.document_type ?? '')
      })
      .catch(() => setSelectedTxn(null))
  }, [selectedDoc?.txn_id])

  useEffect(() => {
    const dropArea = document.getElementById('drop-area')
    const fileInput = document.getElementById('file-upload-input') as HTMLInputElement | null
    if (!dropArea || !fileInput) return

    const preventDragDefaults = (event: Event) => {
      event.preventDefault()
      event.stopPropagation()
    }
    const highlightDropArea = (event: Event) => {
      preventDragDefaults(event)
      dropArea.classList.add('border-accent-cobalt', 'bg-[#EFF4FF]')
    }
    const clearDropArea = (event: Event) => {
      preventDragDefaults(event)
      dropArea.classList.remove('border-accent-cobalt', 'bg-[#EFF4FF]')
    }
    const handleDrop = (event: DragEvent) => {
      clearDropArea(event)
      if (event.dataTransfer?.files.length) void uploadFiles(event.dataTransfer.files)
    }
    const handleFileSelection = () => {
      if (fileInput.files?.length) void uploadFiles(fileInput.files)
    }

    dropArea.addEventListener('dragenter', highlightDropArea)
    dropArea.addEventListener('dragover', highlightDropArea)
    dropArea.addEventListener('dragleave', clearDropArea)
    dropArea.addEventListener('drop', handleDrop)
    fileInput.addEventListener('change', handleFileSelection)

    return () => {
      dropArea.removeEventListener('dragenter', highlightDropArea)
      dropArea.removeEventListener('dragover', highlightDropArea)
      dropArea.removeEventListener('dragleave', clearDropArea)
      dropArea.removeEventListener('drop', handleDrop)
      fileInput.removeEventListener('change', handleFileSelection)
    }
  }, [])

  function handleClick(event: MouseEvent<HTMLDivElement>) {
    const target = event.target
    if (!(target instanceof Element)) return
    const action = target.closest<HTMLElement>('[data-click-action]')?.dataset.clickAction
    if (action?.includes('file-upload-input')) {
      document.getElementById('file-upload-input')?.click()
    } else if (action?.includes('review-panel')) {
      document.getElementById('review-panel')?.scrollIntoView({ behavior: 'smooth' })
    }
  }

  return (
    <div className="theme-dashboard bg-canvas-bg font-sans text-text-main antialiased selection:bg-accent-cobalt selection:text-white" onClick={handleClick} data-uploading={uploading ? "true" : "false"} data-upload-count={uploadResults.length} data-upload-error={uploadError}>
      {/* SIDEBAR NAVIGATION (#172033) */}
      <aside className="fixed left-0 top-0 h-full w-[245px] bg-navy-primary z-50 flex flex-col justify-between select-none text-white border-r border-[#1F2C45]">
        <div className="flex flex-col">
          {/* Brand Header */}
          <div className="px-5 pt-5 pb-4 flex items-center justify-between border-b border-[#1F2C45]">
            <div className="flex items-center gap-2.5">
              <div className="w-7 h-7 rounded-[6px] bg-accent-cobalt flex items-center justify-center text-white shadow-xs">
                <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="layout-grid" aria-hidden="true" className="lucide lucide-layout-grid w-4 h-4"><rect width="7" height="7" x="3" y="3" rx="1"></rect><rect width="7" height="7" x="14" y="3" rx="1"></rect><rect width="7" height="7" x="14" y="14" rx="1"></rect><rect width="7" height="7" x="3" y="14" rx="1"></rect></svg>
              </div>
              <span className="font-display text-[16px] tracking-tight font-bold text-white">FinSight AI</span>
            </div>
            <span className="text-[10px] font-semibold text-slate-300 bg-white/10 px-2 py-0.5 rounded-[4px] tracking-wide font-mono">v2.4</span>
          </div>
          {/* Navigation Links */}
          <nav className="flex flex-col gap-1 px-3 mt-4" data-active-classes="bg-accent-cobalt text-white font-semibold shadow-xs">
            <a className="flex items-center gap-3 px-3 py-2 rounded-[6px] text-slate-300 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="dashboard" href="/finsight_ai_executive_dashboard_final_design_system">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="layout-dashboard" aria-hidden="true" className="lucide lucide-layout-dashboard w-4 h-4 text-slate-400"><rect width="7" height="9" x="3" y="3" rx="1"></rect><rect width="7" height="5" x="14" y="3" rx="1"></rect><rect width="7" height="9" x="14" y="12" rx="1"></rect><rect width="7" height="5" x="3" y="16" rx="1"></rect></svg>
              <span>Dashboard</span>
            </a>
            {/* Active Item: Upload Documents */}
            <a aria-current="page" className="flex items-center gap-3 px-3 py-2 rounded-[6px] transition-colors bg-accent-cobalt text-white font-semibold shadow-xs" data-path="upload-documents" href="/finsight_ai_document_management_processing_workspace">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="upload-cloud" aria-hidden="true" className="lucide lucide-upload-cloud w-4 h-4 text-white"><path d="M12 13v8"></path><path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"></path><path d="m8 17 4-4 4 4"></path></svg>
              <span>Upload Documents</span>
            </a>
            <a className="flex items-center gap-3 px-3 py-2 rounded-[6px] text-slate-300 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="transactions" href="/finsight_ai_transactions_financial_validation_executive_precision">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="receipt" aria-hidden="true" className="lucide lucide-receipt w-4 h-4 text-slate-400"><path d="M12 17V7"></path><path d="M16 8h-6a2 2 0 0 0 0 4h4a2 2 0 0 1 0 4H8"></path><path d="M4 3a1 1 0 0 1 1-1 1.3 1.3 0 0 1 .7.2l.933.6a1.3 1.3 0 0 0 1.4 0l.934-.6a1.3 1.3 0 0 1 1.4 0l.933.6a1.3 1.3 0 0 0 1.4 0l.933-.6a1.3 1.3 0 0 1 1.4 0l.934.6a1.3 1.3 0 0 0 1.4 0l.933-.6A1.3 1.3 0 0 1 19 2a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1 1.3 1.3 0 0 1-.7-.2l-.933-.6a1.3 1.3 0 0 0-1.4 0l-.934.6a1.3 1.3 0 0 1-1.4 0l-.933-.6a1.3 1.3 0 0 0-1.4 0l-.933.6a1.3 1.3 0 0 1-1.4 0l-.934-.6a1.3 1.3 0 0 0-1.4 0l-.933.6a1.3 1.3 0 0 1-.7.2 1 1 0 0 1-1-1z"></path></svg>
              <span>Transactions</span>
            </a>
            <a className="flex items-center gap-3 px-3 py-2 rounded-[6px] text-slate-300 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="anomaly-detection" href="/finsight_ai_anomaly_detection_investigation_executive_pro">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="alert-triangle" aria-hidden="true" className="lucide lucide-alert-triangle w-4 h-4 text-slate-400"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"></path><path d="M12 9v4"></path><path d="M12 17h.01"></path></svg>
              <span>Anomaly Detection</span>
            </a>
            <a className="flex items-center gap-3 px-3 py-2 rounded-[6px] text-slate-300 hover:text-white hover:bg-white/5 transition-colors text-[13px] font-medium" data-path="corrected-reports" href="/finsight_ai_corrected_financial_reports_executive">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="file-check-2" aria-hidden="true" className="lucide lucide-file-check-2 w-4 h-4 text-slate-400"><path d="M10.5 22H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.706.706l3.588 3.588A2.4 2.4 0 0 1 20 8v6"></path><path d="M14 2v5a1 1 0 0 0 1 1h5"></path><path d="m14 20 2 2 4-4"></path></svg>
              <span>Corrected Reports</span>
            </a>
          </nav>
        </div>
        {/* Bottom User Section */}
        <div className="flex flex-col px-4 pb-5 pt-4 border-t border-[#1F2C45] bg-navy-primary">
          <div className="mb-3 px-1">
            <span className="text-[10px] text-slate-400 uppercase tracking-widest font-semibold block mb-0.5">Organization</span>
            <span className="text-[13px] text-slate-200 font-medium truncate block">—</span>
          </div>
          <div className="flex items-center gap-2.5 mb-3 p-2 rounded-[6px] bg-[#1E293F] border border-white/5">
            <div className="w-7 h-7 rounded-full bg-accent-cobalt flex items-center justify-center shrink-0 text-white font-semibold text-[11px]">
              {currentUser.initials}
            </div>
            <div className="min-w-0 flex-1">
              <span className="text-[12px] font-medium text-white block truncate leading-tight">{currentUser.name}</span>
              <span className="text-[10px] text-slate-400 block truncate">{currentUser.role}</span>
            </div>
          </div>
          <div className="flex items-center justify-between pt-1 text-[12px] font-medium text-slate-400 px-1">
            <a className="hover:text-white transition-colors flex items-center gap-1.5" data-path="settings" href="#">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="settings" aria-hidden="true" className="lucide lucide-settings w-3.5 h-3.5"><path d="M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915"></path><circle cx="12" cy="12" r="3"></circle></svg>
              <span>Settings</span>
            </a>
            <a className="hover:text-white transition-colors flex items-center gap-1.5" data-path="login" href="/finsight_ai_luxury_authentication_experience">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="log-out" aria-hidden="true" className="lucide lucide-log-out w-3.5 h-3.5"><path d="m16 17 5-5-5-5"></path><path d="M21 12H9"></path><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path></svg>
              <span>Log out</span>
            </a>
          </div>
        </div>
      </aside>
      {/* MAIN CONTAINER */}
      <div className="pl-[245px]">
        {/* Top Header Bar */}
        <header className="fixed top-0 left-[245px] right-0 h-14 bg-white border-b border-border-hairline z-40 flex items-center justify-between px-8">
          <div className="flex items-center gap-3 text-[13px]">
            <div className="flex items-center gap-2">
              <span className="text-text-muted hover:text-text-main cursor-pointer transition-colors font-medium">Workspace</span>
              <span className="text-slate-300">/</span>
              <span className="text-text-muted font-medium">Documents</span>
            </div>
            <div className="h-4 w-px bg-border-hairline mx-1"></div>
            <span className="text-text-main font-semibold font-display text-[14px]">Document Management</span>
          </div>
          <div className="flex items-center gap-3">
            {/* Global search input */}
            <div className="relative flex items-center">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="search" aria-hidden="true" className="lucide lucide-search w-4 h-4 text-text-muted absolute left-2.5 pointer-events-none"><path d="m21 21-4.34-4.34"></path><circle cx="11" cy="11" r="8"></circle></svg>
              <input className="h-[36px] pl-8 pr-3 rounded-[6px] bg-white border border-border-hairline text-text-main placeholder:text-text-muted text-[13px] w-64 focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt transition-all" placeholder="Search transactions, documents..." type="text" />
            </div>
            {/* Contextual Help Icon */}
            <button aria-label="Contextual Help" className="relative flex items-center justify-center w-[36px] h-[36px] rounded-[6px] text-text-muted hover:text-text-main hover:bg-canvas-bg border border-border-hairline transition-colors" title="Documentation &amp; Support" type="button">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="help-circle" aria-hidden="true" className="lucide lucide-help-circle w-4 h-4"><circle cx="12" cy="12" r="10"></circle><path d="M9 9.5a3 2.5 0 016 0c0 2-2 2-3 3.5"></path><path d="M12 17h.01"></path></svg>
            </button>
            {/* Notification Bell */}
            <button aria-label="Notifications" className="relative flex items-center justify-center w-[36px] h-[36px] rounded-[6px] text-text-muted hover:text-text-main hover:bg-canvas-bg border border-border-hairline transition-colors" type="button">
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="bell" aria-hidden="true" className="lucide lucide-bell w-4 h-4"><path d="M10.268 21a2 2 0 0 0 3.464 0"></path><path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"></path></svg>
              <span className="absolute top-2 right-2 w-1.5 h-1.5 rounded-full bg-sem-critical"></span>
            </button>
            <div className="h-4 w-px bg-border-hairline"></div>
            {/* User Profile Avatar */}
            <div className="flex items-center gap-2.5 cursor-pointer group p-1 pr-2 rounded-[6px] hover:bg-canvas-bg transition-colors">
              <div className="w-7 h-7 rounded-full bg-accent-cobalt text-white flex items-center justify-center text-[11px] font-semibold">
                —
              </div>
              <div className="hidden md:flex flex-col text-left">
                <span className="text-[12px] font-semibold text-text-main leading-tight">—</span>
                <span className="text-[10px] text-text-muted leading-tight">—</span>
              </div>
              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-down" aria-hidden="true" className="lucide lucide-chevron-down w-3.5 h-3.5 text-text-muted group-hover:text-text-main transition-colors ml-0.5"><path d="m6 9 6 6 6-6"></path></svg>
            </div>
          </div>
        </header>
        {/* CONTENT WRAPPER */}
        <main className="relative pt-14 bg-canvas-bg min-h-screen"><div className="flex flex-col w-full">
          {/* PRIMARY WORKSPACE CONTAINER */}
          <div className="px-8 py-6 space-y-6 max-w-[1560px] mx-auto w-full">
            {/* TOP INTRODUCTORY & ACTIONS BAR */}
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-1">
              <div>
                <h1 className="font-headline-lg text-headline-lg font-bold text-navy-primary tracking-tight">Document Management</h1>
                <p className="font-body-md text-body-md text-text-muted mt-0.5">Upload, process, and review your financial documents in one workspace.</p>
              </div>
              <div className="flex items-center gap-2.5 shrink-0"><button className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] bg-white border border-border-hairline text-text-main hover:text-accent-cobalt font-medium text-xs hover:bg-[#F9FAFB] hover:border-slate-300 transition-all shadow-xs" type="button"><svg className="lucide lucide-history text-text-muted" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"></path><path d="M3 3v5h5"></path><path d="M12 7v5l4 2"></path></svg><span>View Processing History</span></button><button className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-[6px] bg-accent-cobalt hover:bg-accent-cobalt-hover text-white font-medium text-xs shadow-xs transition-all active:scale-[0.99] border border-blue-700/60" data-click-action="file-upload-input" type="button"><svg className="lucide lucide-upload-cloud text-white" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M12 13v8"></path><path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"></path><path d="m8 17 4-4 4 4"></path></svg><span>Upload Documents</span></button></div>
            </div>
            {/* WORKSPACE TOP GRID (UPLOAD & ACTIVE IN-FLIGHT QUEUE) */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
              {/* LEFT COL: UPLOAD EXPERIENCE & BATCH OVERVIEW (7 Cols) */}
              <div className="lg:col-span-7 space-y-4">
                {/* DROPZONE COMPONENT */}
                <div className="bg-card-surface rounded-card border border-border-hairline p-5 shadow-xs">
                  <div className="flex flex-wrap items-center justify-between gap-3 pb-3 mb-4 border-b border-border-hairline">
                    <div className="flex items-center gap-2.5">
                      <span className="font-headline-sm text-headline-sm text-navy-primary font-bold">Document Intake</span>
                      <span className="text-[11px] font-semibold text-slate-700 bg-canvas-bg px-2.5 py-0.5 rounded border-[1.5px] border-slate-300 font-mono shadow-xs">ENCRYPTED 256-BIT</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <label className="font-label-sm text-label-sm text-text-muted shrink-0" htmlFor="default-classification">Classification:</label>
                      <div className="relative min-w-[190px]">
                        <select className="w-full h-8 pl-3 pr-8 bg-white border border-border-hairline rounded-btn font-label-md text-xs text-text-main font-medium focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt cursor-pointer appearance-none shadow-xs" id="default-classification">
                          <option value="auto">Automatic Classification</option>
                          <option value="sales_inv">Sales Invoice</option>
                          <option value="purch_inv">Purchase Invoice</option>
                          <option value="payment_rec">Payment Record</option>
                          <option value="other">Other Financial Document</option>
                        </select>
                        <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-down" aria-hidden="true" className="lucide lucide-chevron-down w-3.5 h-3.5 text-text-muted absolute right-2.5 top-2.5 pointer-events-none"><path d="m6 9 6 6 6-6"></path></svg>
                      </div>
                    </div>
                  </div>
                  <div className="border-[1.5px] border-dashed border-[#D0D5DD] rounded-btn bg-[#FAFBFC] hover:bg-white hover:border-accent-cobalt transition-all p-7 text-center group cursor-pointer relative" id="drop-area">
                    <input accept=".pdf" className="hidden" id="file-upload-input" multiple type="file" />
                    <div className="w-11 h-11 mx-auto rounded-full bg-[#EFF4FF] flex items-center justify-center text-accent-cobalt mb-3 group-hover:scale-105 transition-transform shadow-xs">
                      <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="upload-cloud" aria-hidden="true" className="lucide lucide-upload-cloud w-5 h-5"><path d="M12 13v8"></path><path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"></path><path d="m8 17 4-4 4 4"></path></svg>
                    </div>
                    <p className="font-headline-sm text-sm font-semibold text-text-main mb-1">Drag and drop your financial documents here</p>
                    <p className="font-body-sm text-body-sm text-text-muted max-w-md mx-auto mb-4">Upload PDF documents to begin automated financial extraction, checksum verification, and anomaly detection.</p>
                    <div className="flex items-center justify-center gap-3">
                      <button className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-[6px] bg-white border border-[#D0D5DD] hover:border-accent-cobalt text-text-main hover:text-accent-cobalt font-medium text-xs hover:bg-[#F9FAFB] transition-all shadow-xs" data-click-action="file-upload-input" type="button"><svg className="lucide lucide-file-plus text-accent-cobalt" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z"></path><path d="M14 2v5a1 1 0 0 0 1 1h5"></path><path d="M9 15h6"></path><path d="M12 18v-6"></path></svg><span>Browse Files</span></button>
                    </div>
                    <div className="mt-5 pt-3.5 border-t border-[#EEF2F6] flex flex-wrap items-center justify-center gap-3 text-[11px] text-text-muted font-normal">
                      <span>Supported format: <strong className="font-semibold text-text-main">PDF</strong></span>
                      <span className="text-slate-300">•</span>
                      <span>Max file size: <strong className="font-semibold text-text-main">25 MB</strong></span>
                      <span className="text-slate-300">•</span>
                      <span>Batch ingestion supported</span>
                    </div>
                  </div>
                </div>
                {/* BATCH PROCESSING SUMMARY CARD */}
                {hasDocuments ? (
                  <div className="bg-card-surface rounded-card border border-border-hairline p-5 shadow-xs space-y-4">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-border-hairline">
                      <div>
                        <p className="font-body-sm text-[11px] text-text-muted">Active Ingestion Batch • {uploadResults.length} Documents</p>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="bg-card-surface rounded-card border border-border-hairline p-5 shadow-xs">
                    <div className="flex flex-col items-center justify-center py-6 text-center gap-1.5">
                      <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5 text-slate-400"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><path d="M14 2v6h6"></path></svg>
                      <p className="text-xs text-text-muted">No active batch. Upload documents to start one.</p>
                    </div>
                  </div>
                )}
              </div>
              {/* RIGHT COL: ACTIVE UPLOAD QUEUE (5 Cols) */}
              <div className="lg:col-span-5 bg-card-surface rounded-card border border-border-hairline p-5 shadow-xs flex flex-col justify-between overflow-hidden">
                <div>
                  <div className="flex items-center justify-between pb-3 mb-3 border-b border-border-hairline flex-wrap gap-2"><div className="flex items-center gap-2 flex-wrap"><h3 className="text-sm font-semibold text-text-main">Active Upload Queue</h3>{uploadResults.length > 0 && (<span className="px-2.5 py-0.5 text-xs font-semibold rounded-full bg-[#EFF4FF] text-accent-cobalt border-[1.5px] border-accent-cobalt/30 shadow-xs">{uploadResults.length} In Queue</span>)}</div><div className="flex items-center gap-2 shrink-0"><button className="inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium text-white bg-accent-cobalt hover:bg-accent-cobalt-hover border border-blue-700/60 rounded-[6px] shadow-xs transition-all active:scale-[0.99] disabled:opacity-50 disabled:cursor-not-allowed" disabled={!hasDocuments && !uploading} type="button"><svg className="lucide lucide-upload-cloud" fill="none" height="12" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="12" xmlns="http://www.w3.org/2000/svg"><path d="M12 13v8"></path><path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"></path><path d="m8 17 4-4 4 4"></path></svg><span>Upload All</span></button><button className="inline-flex items-center px-2.5 py-1 text-xs font-medium text-text-muted hover:text-text-main bg-white border border-[#D0D5DD] hover:bg-canvas-bg hover:border-slate-300 rounded-[6px] shadow-xs transition-colors disabled:opacity-50 disabled:cursor-not-allowed" disabled={!hasDocuments && !uploading} type="button"><span>Cancel All</span></button></div></div>
                  <div className="space-y-3">
                    {uploadResults.length === 0 ? (
                      <div className="flex flex-col items-center justify-center py-10 text-center gap-1.5">
                        <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5 text-slate-400"><path d="M12 13v8"></path><path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"></path><path d="m8 17 4-4 4 4"></path></svg>
                        <p className="text-xs text-text-muted">No files in the queue. Drop a PDF to get started.</p>
                      </div>
                    ) : (
                      uploadResults.map((item) => (
                        <div key={item.filename} className="p-3 bg-canvas-bg rounded-btn border border-border-hairline flex items-center justify-between gap-2">
                          <span className="font-label-md text-xs font-semibold text-text-main truncate block">{item.filename}</span>
                          <span className="text-[11px] font-medium text-text-muted">{item.status}</span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
                <div className="pt-3 mt-3 border-t border-border-hairline flex items-center justify-between text-[11px] text-text-muted font-mono">
                  <span>Worker: —</span>
                  <span>Avg Latency: —</span>
                </div>
              </div>
            </div>
            {/* PIPELINE STEPPER WORKFLOW BANNER */}
            <div className="bg-card-surface rounded-card border border-border-hairline p-5 shadow-xs">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-4 mb-4 border-b border-border-hairline">
                <div className="flex items-center gap-2.5">
                  <div className={`w-2 h-2 rounded-full ${hasDocuments ? 'bg-accent-cobalt animate-ping' : 'bg-slate-300'}`}></div>
                  <span className="font-headline-sm text-headline-sm text-navy-primary font-bold">End-to-End Processing Workflow</span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="font-label-sm text-label-sm text-text-muted">Active Pipeline Target:</span>
                  <span className="font-mono text-xs font-medium text-text-muted bg-canvas-bg px-2.5 py-0.5 rounded border-[1.5px] border-border-hairline shadow-xs">{selectedDoc ? selectedDoc.filename : 'None selected'}</span>
                </div>
              </div>
              {/* 6-Stage Horizontal Enterprise Stepper */}
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 relative">
                {[
                  { num: 1, label: 'Document Received' },
                  { num: 2, label: 'Content Extraction' },
                  { num: 3, label: 'Field Identification' },
                  { num: 4, label: 'Rule Validation' },
                  { num: 5, label: 'AI Anomaly Scan' },
                  { num: 6, label: 'Final Ledger Post' },
                ].map((stage) => (
                  <div
                    key={stage.num}
                    className={`relative flex flex-col items-center text-center p-2.5 rounded-btn border ${hasDocuments
                      ? 'bg-[#F8F9FA] border-border-hairline'
                      : 'bg-white border-dashed border-border-hairline opacity-75'
                      }`}
                  >
                    <div
                      className={`w-6 h-6 rounded-full flex items-center justify-center mb-1.5 ${hasDocuments
                        ? 'bg-sem-success text-white shadow-xs'
                        : 'bg-canvas-bg border border-border-hairline text-text-muted'
                        }`}
                    >
                      {hasDocuments ? (
                        <svg className="w-3.5 h-3.5 text-white" fill="none" height="24" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.5" viewBox="0 0 24 24" width="24" xmlns="http://www.w3.org/2000/svg"><path d="M20 6 9 17l-5-5"></path></svg>
                      ) : (
                        <span className="text-[10px] font-mono font-semibold">{stage.num}</span>
                      )}
                    </div>
                    <span className={`font-label-sm text-[11px] leading-tight ${hasDocuments ? 'text-text-main font-semibold' : 'text-text-muted font-medium'}`}>{stage.label}</span>
                    <span className={`text-[10px] font-mono mt-0.5 ${hasDocuments ? 'text-sem-success' : 'text-text-muted'}`}>
                      {hasDocuments ? `Stage ${stage.num} • Done` : 'Pending'}
                    </span>
                  </div>
                ))}
              </div>
            </div>
            {/* EXCEPTION CALLOUT (Only shown on real upload error) */}
            {uploadError && (
              <div className="bg-white border-l-4 border-l-sem-critical border-t border-r border-b border-border-hairline rounded-r-[8px] p-5 shadow-xs flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
                <div className="flex items-start gap-3.5">
                  <div className="min-w-0">
                    <span className="font-headline-sm text-xs font-bold text-navy-primary tracking-tight">Processing Exception: Document Extraction Failed</span>
                    <p className="font-body-sm text-xs text-text-muted mt-1 leading-normal">{uploadError}</p>
                  </div>
                </div>
              </div>
            )}
            {/* DOCUMENT REGISTER (DATA MANAGEMENT TABLE) */}
            <div className="bg-card-surface rounded-card border border-border-hairline shadow-xs overflow-hidden" id="register">
              {/* Filter Bar */}
              <div className="p-4 border-b border-border-hairline flex flex-col xl:flex-row items-stretch xl:items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2.5 flex-1">
                  {/* Search Field */}
                  <div className="relative min-w-[260px] flex-1 max-w-sm">
                    <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="search" aria-hidden="true" className="lucide lucide-search w-3.5 h-3.5 text-text-muted absolute left-3 top-2.5 pointer-events-none"><path d="m21 21-4.34-4.34"></path><circle cx="11" cy="11" r="8"></circle></svg>
                    <input className="w-full h-8 pl-9 pr-3 rounded-btn bg-white border border-border-hairline text-text-main placeholder:text-text-muted font-body-sm text-xs focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt" placeholder="Filter by document name, ref, or vendor..." type="text" />
                  </div>
                  {/* Classification Filter */}
                  <div className="relative">
                    <select className="h-8 pl-2.5 pr-7 bg-white border border-border-hairline rounded-btn font-label-md text-xs text-text-main focus:outline-none focus:ring-1 focus:ring-accent-cobalt cursor-pointer appearance-none">
                      <option>All Classifications</option>
                      <option>Sales Invoice</option>
                      <option>Purchase Invoice</option>
                      <option>Payment Record</option>
                      <option>Other Financial Document</option>
                    </select>
                    <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-down" aria-hidden="true" className="lucide lucide-chevron-down w-3 h-3 text-text-muted absolute right-2 top-2.5 pointer-events-none"><path d="m6 9 6 6 6-6"></path></svg>
                  </div>
                  {/* Status Filter */}
                  <div className="relative">
                    <select className="h-8 pl-2.5 pr-7 bg-white border border-border-hairline rounded-btn font-label-md text-xs text-text-main focus:outline-none focus:ring-1 focus:ring-accent-cobalt cursor-pointer appearance-none">
                      <option>Status: All</option>
                      <option>Completed</option>
                      <option>Processing</option>
                      <option>Failed</option>
                      <option>Queued</option>
                    </select>
                    <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-down" aria-hidden="true" className="lucide lucide-chevron-down w-3 h-3 text-text-muted absolute right-2 top-2.5 pointer-events-none"><path d="m6 9 6 6 6-6"></path></svg>
                  </div>
                  {/* Date Filter */}
                  <div className="relative">
                    <select className="h-8 pl-2.5 pr-7 bg-white border border-border-hairline rounded-btn font-label-md text-xs text-text-main focus:outline-none focus:ring-1 focus:ring-accent-cobalt cursor-pointer appearance-none">
                      <option>Last 30 days</option>
                      <option>Today</option>
                      <option>This Quarter</option>
                      <option>Custom Range</option>
                    </select>
                    <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="calendar" aria-hidden="true" className="lucide lucide-calendar w-3 h-3 text-text-muted absolute right-2 top-2.5 pointer-events-none"><path d="M8 2v3"></path><path d="M16 2v3"></path><rect x="3" y="3" width="18" height="18" rx="2"></rect><path d="M3 9h18"></path></svg>
                  </div>
                </div>
                {/* Export & Refresh */}
                <div className="flex items-center gap-2 shrink-0"><button className="h-8 px-2.5 rounded-[6px] bg-white border border-border-hairline text-text-main hover:text-accent-cobalt font-medium text-xs hover:bg-canvas-bg hover:border-slate-300 inline-flex items-center gap-1.5 shadow-xs transition-colors disabled:opacity-50 disabled:cursor-not-allowed" disabled={!hasDocuments} type="button"><svg className="lucide lucide-download text-text-muted" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M12 15V3"></path><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><path d="m7 10 5 5 5-5"></path></svg><span>Export Log</span></button><button className="h-8 w-8 inline-flex items-center justify-center rounded-[6px] bg-white border border-border-hairline text-text-muted hover:text-text-main hover:bg-canvas-bg hover:border-slate-300 shadow-xs transition-colors" title="Refresh Table" type="button"><svg className="lucide lucide-refresh-cw" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"></path><path d="M21 3v5h-5"></path><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"></path><path d="M8 16H3v5"></path></svg></button></div>
              </div>
              {/* Table Container */}
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-canvas-bg border-b border-border-hairline text-[11px] font-semibold text-text-muted tracking-wider uppercase font-mono">
                      <th className="py-2.5 px-4">Document Reference</th>
                      <th className="py-2.5 px-4">Filename</th>
                      <th className="py-2.5 px-4">Classification</th>
                      <th className="py-2.5 px-4">Upload Date</th>
                      <th className="py-2.5 px-4">Processing Status</th>
                      <th className="py-2.5 px-4 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-hairline text-xs font-medium">
                    {!hasDocuments ? (
                      <tr>
                        <td colSpan={6} className="py-12 px-4 text-center">
                          <div className="flex flex-col items-center justify-center gap-1.5">
                            <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5 text-slate-400"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><path d="M14 2v6h6"></path></svg>
                            <p className="text-xs text-text-muted">No documents yet. Upload your first document to see it here.</p>
                          </div>
                        </td>
                      </tr>
                    ) : (
                      uploadResults.map((doc) => (
                        <tr key={doc.filename} className="hover:bg-[#F9FAFB] transition-colors">
                          <td className="py-3 px-4 font-mono font-bold text-navy-primary">{doc.txn_id ?? '—'}</td>
                          <td className="py-3 px-4 text-text-main font-semibold">{doc.filename}</td>
                          <td className="py-3 px-4">{doc.document_type ?? '—'}</td>
                          <td className="py-3 px-4 text-text-muted font-mono text-[11px]">Just now</td>
                          <td className="py-3 px-4">{doc.status}</td>
                          <td className="py-3 px-4 text-right">
                            <button className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[6px] bg-white border border-border-hairline text-text-main hover:text-accent-cobalt text-xs font-medium hover:bg-canvas-bg hover:border-accent-cobalt shadow-xs transition-colors" onClick={() => setSelectedDoc(doc)} type="button">
                              <span>Open Document</span>
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
              {/* Pagination */}
              <div className="p-3.5 bg-white border-t border-border-hairline flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-text-muted">
                <div className="flex items-center gap-2">
                  <span>Showing <strong className="font-semibold text-text-main font-mono">{uploadResults.length}</strong> of <strong className="font-semibold text-text-main font-mono">{uploadResults.length}</strong> documents</span>
                </div>
                <div className="flex items-center gap-4">
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-text-muted">Rows per page:</span>
                    <div className="relative">
                      <select className="h-7 pl-2.5 pr-6 bg-canvas-bg border border-border-hairline rounded font-mono text-xs text-text-main focus:outline-none cursor-pointer appearance-none">
                        <option>10</option>
                        <option>25</option>
                        <option>50</option>
                      </select>
                      <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-down" aria-hidden="true" className="lucide lucide-chevron-down w-3 h-3 text-text-muted absolute right-1.5 top-2 pointer-events-none"><path d="m6 9 6 6 6-6"></path></svg>
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button className="h-7 w-7 rounded border border-border-hairline flex items-center justify-center hover:bg-canvas-bg disabled:opacity-40 transition-colors" disabled>
                      <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-left" aria-hidden="true" className="lucide lucide-chevron-left w-3.5 h-3.5"><path d="m15 18-6-6 6-6"></path></svg>
                    </button>
                    <span className="px-2 font-mono text-xs font-semibold text-text-main">Page 1 of 1</span>
                    <button className="h-7 w-7 rounded border border-border-hairline flex items-center justify-center hover:bg-canvas-bg disabled:opacity-40 transition-colors" disabled={!hasDocuments}>
                      <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-right" aria-hidden="true" className="lucide lucide-chevron-right w-3.5 h-3.5"><path d="m9 18 6-6-6-6"></path></svg>
                    </button>
                  </div>
                </div>
              </div>
            </div>
            {/* DEDICATED DOCUMENT REVIEW WORKSPACE (INSPECTION PANEL) */}
            {selectedDoc && (
              <div className="bg-card-surface rounded-card border border-border-hairline shadow-xs overflow-hidden" id="review-panel">
                {/* Review Workspace Header */}
                <div className="px-6 py-4 bg-white border-b border-border-hairline flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                  <div className="flex items-start gap-3.5 min-w-0">
                    <div className="w-9 h-9 rounded-btn bg-[#EFF4FF] text-accent-cobalt flex items-center justify-center shrink-0 border border-border-hairline mt-0.5 shadow-xs">
                      <svg className="lucide lucide-file-check-2 w-4 h-4 text-accent-cobalt" fill="none" height="24" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="24" xmlns="http://www.w3.org/2000/svg"><path d="M10.5 22H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.706.706l3.588 3.588A2.4 2.4 0 0 1 20 8v6"></path><path d="M14 2v5a1 1 0 0 0 1 1h5"></path><path d="m14 20 2 2 4-4"></path></svg>
                    </div>
                    <div className="flex flex-col min-w-0">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <span className="font-label-md text-sm text-text-muted font-medium">Document Review:</span>
                        <h2 className="font-headline-sm text-headline-sm font-bold text-navy-primary tracking-tight">invoice_alpha.pdf</h2>
                        <span className="font-mono text-xs text-text-muted font-normal tabular-nums">(DOC-2026-00500)</span>
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded bg-white border border-slate-300 text-text-main font-mono text-[10px] font-bold uppercase tracking-wider shadow-xs"><span className="w-1.5 h-1.5 rounded-full bg-accent-cobalt animate-pulse"></span><span>IN PROGRESS</span></span>
                      </div>
                      <p className="font-body-sm text-body-sm text-text-muted mt-1 leading-normal">Automated OCR and rule validation completed. Review fields below before ledger synchronization.</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0 self-start lg:self-center"><button className="h-7 px-2.5 bg-white hover:bg-[#F5F6F8] border border-border-hairline hover:border-slate-300 text-text-main hover:text-accent-cobalt rounded-[6px] font-medium text-xs inline-flex items-center gap-1.5 transition-colors shadow-xs" type="button"><svg className="lucide lucide-download text-text-muted" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M12 15V3"></path><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><path d="m7 10 5 5 5-5"></path></svg><span>Download Original PDF</span></button><button className="h-7 px-2.5 bg-white hover:bg-[#F5F6F8] border border-border-hairline hover:border-slate-300 text-text-main hover:text-accent-cobalt rounded-[6px] font-medium text-xs inline-flex items-center gap-1.5 transition-colors shadow-xs" type="button"><svg className="lucide lucide-code-2 text-text-muted" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="m18 16 4-4-4-4"></path><path d="m6 8-4 4 4 4"></path><path d="m14.5 4-5 16"></path></svg><span>Export Extracted JSON</span></button><button className="h-7 w-7 inline-flex items-center justify-center rounded-[6px] border border-border-hairline text-text-muted hover:text-text-main hover:bg-[#F5F6F8] hover:border-slate-300 transition-colors shrink-0 shadow-xs" title="Close Preview" type="button"><svg className="lucide lucide-x" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M18 6 6 18"></path><path d="m6 6 12 12"></path></svg></button></div>
                </div>
                {/* TWO-COLUMN WORKSPACE: LEFT PREVIEW + RIGHT EXTRACTED METRICS */}
                <div className="grid grid-cols-1 lg:grid-cols-12 divide-y lg:divide-y-0 lg:divide-x divide-border-hairline">
                  {/* LEFT COLUMN: HIGH-PRECISION PDF INVOICE PREVIEW (6 Cols) */}
                  <div className="lg:col-span-6 bg-[#EDEFF2] p-5 flex flex-col">
                    {/* Viewport Bar */}
                    <div className="bg-white rounded-t-btn border border-border-hairline px-3 py-2 flex items-center justify-between text-xs text-text-muted">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[11px] font-semibold text-text-main">Page</span>
                        <button className="h-6 w-6 rounded border border-border-hairline flex items-center justify-center hover:bg-canvas-bg"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-left" aria-hidden="true" className="lucide lucide-chevron-left w-3 h-3"><path d="m15 18-6-6 6-6"></path></svg></button>
                        <span className="font-mono text-[11px] font-semibold text-text-main">1 / 2</span>
                        <button className="h-6 w-6 rounded border border-border-hairline flex items-center justify-center hover:bg-canvas-bg"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="chevron-right" aria-hidden="true" className="lucide lucide-chevron-right w-3 h-3"><path d="m9 18 6-6-6-6"></path></svg></button>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button className="h-6 w-6 rounded border border-border-hairline flex items-center justify-center hover:bg-canvas-bg" title="Zoom out"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="minus" aria-hidden="true" className="lucide lucide-minus w-3 h-3"><path d="M5 12h14"></path></svg></button>
                        <span className="font-mono text-[11px] text-text-main px-1">100%</span>
                        <button className="h-6 w-6 rounded border border-border-hairline flex items-center justify-center hover:bg-canvas-bg" title="Zoom in"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="plus" aria-hidden="true" className="lucide lucide-plus w-3 h-3"><path d="M5 12h14"></path><path d="M12 5v14"></path></svg></button>
                        <button className="h-6 px-2 rounded border border-border-hairline text-[11px] font-medium hover:bg-canvas-bg ml-1">Fit to Page</button>
                      </div>
                      <div className="flex items-center gap-1">
                        <button className="h-6 w-6 rounded hover:bg-canvas-bg flex items-center justify-center text-text-muted hover:text-text-main" title="Print"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="printer" aria-hidden="true" className="lucide lucide-printer w-3.5 h-3.5"><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"></path><path d="M6 9V3a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v6"></path><rect x="6" y="14" width="12" height="8" rx="1"></rect></svg></button>
                        <button className="h-6 w-6 rounded hover:bg-canvas-bg flex items-center justify-center text-text-muted hover:text-text-main" title="Open Fullscreen"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="maximize-2" aria-hidden="true" className="lucide lucide-maximize-2 w-3.5 h-3.5"><path d="M15 3h6v6"></path><path d="m21 3-7 7"></path><path d="m3 21 7-7"></path><path d="M9 21H3v-6"></path></svg></button>
                      </div>
                    </div>
                    {previewUrls[selectedDoc.filename] ? (
                      <iframe
                        src={previewUrls[selectedDoc.filename]}
                        title={selectedDoc.filename}
                        className="w-full h-[640px] rounded border border-border-hairline bg-white"
                      />
                    ) : (
                      <div className="bg-white border border-border-hairline rounded shadow-sm p-12 text-center text-xs text-text-muted">
                        Preview unavailable for {selectedDoc.filename}
                      </div>
                    )}
                  </div>
                  {/* RIGHT COLUMN: EXTRACTED FINANCIAL INFORMATION & AUDIT TRAIL (6 Cols) */}
                  <div className="lg:col-span-6 bg-white p-5 flex flex-col justify-between space-y-6">
                    <div className="space-y-5">
                      {/* Confidence & Checksum Notification */}
                      <div className="rounded-card border-[1.5px] border-accent-cobalt/20 border-l-4 border-l-accent-cobalt bg-gradient-to-r from-[#EFF4FF]/40 via-white to-white p-4 shadow-xs relative overflow-hidden"><div className="flex flex-col gap-3.5"><div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3.5"><div className="flex items-start gap-3"><div className="w-8 h-8 rounded-[6px] bg-white border-[1.5px] border-accent-cobalt/30 flex items-center justify-center shrink-0 mt-0.5 text-accent-cobalt shadow-xs"><svg className="lucide lucide-file-check-2 text-accent-cobalt" fill="none" height="16" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="16" xmlns="http://www.w3.org/2000/svg"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path><path d="m9 12 2 2 4-4"></path></svg></div><div className="min-w-0"><div className="flex items-center gap-2 flex-wrap"><h4 className="font-headline-sm text-[13px] font-bold text-navy-primary tracking-tight">Automated Ingestion &amp; Arithmetic Validation</h4><span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded bg-[#EDF8F3] border-[1.5px] border-[#A1DFC6] text-sem-success font-mono text-[10px] font-bold uppercase tracking-wider shadow-xs"><span className="w-1.5 h-1.5 rounded-full bg-sem-success animate-pulse"></span><span>{selectedTxn?.status === 'valid' ? 'VERIFIED' : selectedTxn?.status === 'calc_error' ? 'CALC ERROR' : (selectedTxn?.status?.toUpperCase() ?? 'PENDING')}</span></span></div><p className="font-body-sm text-xs text-text-muted mt-1 leading-relaxed">{selectedTxn?.problems?.length ? `${selectedTxn.problems.length} validation issue(s) detected.` : 'Line-item aggregates match statement values.'}</p></div></div><div className="flex flex-col items-end gap-1.5 shrink-0 self-start sm:self-center bg-white px-3.5 py-2 rounded-[6px] border-[1.5px] border-border-hairline shadow-xs min-w-[130px]"><div className="flex items-baseline justify-between w-full gap-2"><span className="text-[9px] uppercase font-mono tracking-wider text-text-muted font-semibold">Confidence</span><span className="font-mono text-base font-bold text-navy-primary tabular-nums tracking-tight leading-none">{selectedTxn ? `${selectedTxn.anomaly_score != null ? Math.max(0, Math.min(100, Math.round((1 - selectedTxn.anomaly_score) * 100))) : (selectedTxn.anomaly ? 0 : 100)}%` : '—'}</span></div><div className="w-full h-1 bg-[#E4E7EC] rounded-full overflow-hidden"><div className="h-full bg-accent-cobalt rounded-full transition-all duration-300" style={{ width: selectedTxn ? `${selectedTxn.anomaly_score != null ? Math.max(0, Math.min(100, Math.round((1 - selectedTxn.anomaly_score) * 100))) : (selectedTxn.anomaly ? 0 : 100)}%` : '0%' }}></div></div></div></div><div className="pt-2.5 border-t border-border-hairline flex flex-wrap items-center justify-between gap-2 text-[10px] font-mono text-text-muted"><div className="flex flex-wrap items-center gap-2"><span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded bg-white border-[1.5px] border-slate-300 text-text-main shadow-xs font-semibold"><svg className="text-accent-cobalt" fill="none" height="11" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" viewBox="0 0 24 24" width="11" xmlns="http://www.w3.org/2000/svg"><rect height="18" rx="2" width="18" x="3" y="3"></rect><path d="m9 12 2 2 4-4"></path></svg>Model: FinSight ML + {selectedTxn?.document?.read_method === 'ocr' ? 'OCR' : 'PDF'} Engine</span><span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded bg-[#EFF4FF] border-[1.5px] border-accent-cobalt/30 text-accent-cobalt font-mono text-[10px] font-bold uppercase tracking-wider shadow-xs"><span className="w-1.5 h-1.5 rounded-full bg-accent-cobalt animate-pulse"></span><span>{selectedTxn?.anomaly ? 'SUSPICIOUS' : (selectedTxn?.problems?.length ? 'ISSUES FOUND' : 'OPTIMAL')}</span></span></div><span className="text-text-muted text-[10px] bg-white px-2 py-0.5 rounded border-[1.5px] border-slate-300 font-mono shadow-xs">Checksum: <span className="text-navy-primary font-bold">a8f0...9e12</span></span></div></div></div>
                      {/* Structured Editable Fields Form */}
                      <div>
                        <div className="flex items-center justify-between mb-3 pb-1 border-b border-border-hairline">
                          <span className="font-label-md text-xs font-bold uppercase tracking-wider text-text-muted font-mono">Parsed Financial Entities</span>
                          <span className="text-[11px] text-text-muted">Click any field to calibrate</span>
                        </div>
                        <div className="grid grid-cols-2 gap-3.5">
                          {/* Field 1: Reference */}
                          <div className="space-y-1">
                            <label className="font-label-sm text-[11px] font-semibold text-text-muted flex items-center justify-between">
                              <span>Invoice Reference</span>
                              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="check" aria-hidden="true" className="lucide lucide-check w-3 h-3 text-sem-success"><path d="M20 6 9 17l-5-5"></path></svg>
                            </label>
                            <input className="w-full h-8 px-2.5 rounded-btn bg-canvas-bg border border-border-hairline font-mono text-xs text-text-main font-semibold focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt" type="text" value={selectedTxn?.reference ?? selectedDoc.txn_id ?? "—"} />
                          </div>
                          {/* Field 2: Supplier Name */}
                          <div className="space-y-1">
                            <label className="font-label-sm text-[11px] font-semibold text-text-muted flex items-center justify-between">
                              <span>Supplier Name</span>
                              <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-lucide="check" aria-hidden="true" className="lucide lucide-check w-3 h-3 text-sem-success"><path d="M20 6 9 17l-5-5"></path></svg>
                            </label>
                            <input className="w-full h-8 px-2.5 rounded-btn bg-canvas-bg border border-border-hairline font-body-sm text-xs text-text-main font-semibold focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt" type="text" value={selectedTxn?.party ?? "—"} />
                          </div>
                          {/* Field 3: Invoice Date */}
                          <div className="space-y-1">
                            <label className="font-label-sm text-[11px] font-semibold text-text-muted">Invoice Date</label>
                            <input className="w-full h-8 px-2.5 rounded-btn bg-canvas-bg border border-border-hairline font-mono text-xs text-text-main focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt" type="text" value={selectedTxn?.date ?? "—"} />
                          </div>
                          {/* Field 4: Currency */}
                          <div className="space-y-1">
                            <label className="font-label-sm text-[11px] font-semibold text-text-muted">Currency Code</label>
                            <input className="w-full h-8 px-2.5 rounded-btn bg-canvas-bg border border-border-hairline font-mono text-xs text-text-main font-bold focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt" type="text" value="LKR" />
                          </div>
                          {/* Field 5: Quantity */}
                          <div className="space-y-1">
                            <label className="font-label-sm text-[11px] font-semibold text-text-muted">Subtotal (LKR)</label>
                            <input className="w-full h-8 px-2.5 rounded-btn bg-canvas-bg border border-border-hairline font-mono text-xs text-text-main tabular-nums focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt" type="text" value={selectedTxn?.extracted?.subtotal != null ? selectedTxn.extracted.subtotal.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—"} />
                          </div>
                          {/* Field 8: Tax */}
                          <div className="space-y-1">
                            <label className="font-label-sm text-[11px] font-semibold text-text-muted">Tax / VAT 10% (LKR)</label>
                            <input className="w-full h-8 px-2.5 rounded-btn bg-canvas-bg border border-border-hairline font-mono text-xs text-text-main tabular-nums focus:outline-none focus:ring-1 focus:ring-accent-cobalt focus:border-accent-cobalt" type="text" value={selectedTxn?.extracted?.tax != null ? selectedTxn.extracted.tax.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—"} />
                          </div>
                        </div>
                        <div className="mt-3.5 flex items-center justify-between gap-2 pb-2 border-b border-border-hairline">
                          <span className="text-[11px] font-medium text-text-muted">Detected Document Type</span>
                          <select
                            className="h-7 pl-2.5 pr-6 bg-white border border-border-hairline rounded-btn text-xs font-medium text-text-main focus:outline-none focus:ring-1 focus:ring-accent-cobalt"
                            value={docTypeOverride || selectedTxn?.doc_type || selectedDoc.document_type || 'sales_invoice'}
                            onChange={(e) => setDocTypeOverride(e.target.value)}
                          >
                            <option value="sales_invoice">Sales Invoice</option>
                            <option value="purchase_invoice">Purchase Invoice</option>
                            <option value="payment_record">Payment Record</option>
                            <option value="other">Other Financial Document</option>
                          </select>
                        </div>
                        {(selectedTxn?.extracted?.line_items ?? selectedTxn?.extracted?.items)?.filter((item) => item.qty != null).length ? (
                          <div className="mt-3 border border-border-hairline rounded-btn overflow-hidden">
                            <div className="px-3 py-1.5 bg-canvas-bg border-b border-border-hairline text-[10px] font-mono font-semibold text-text-muted uppercase tracking-wider">
                              Extracted Line Items ({(selectedTxn?.extracted?.line_items ?? selectedTxn?.extracted?.items)?.filter((item) => item.qty != null).length})
                            </div>
                            <table className="w-full text-left border-collapse text-xs">
                              <thead>
                                <tr className="bg-canvas-bg/60 border-b border-border-hairline text-[10px] font-mono font-semibold text-text-muted uppercase tracking-wider">
                                  <th className="px-3 py-1.5">Item</th>
                                  <th className="px-3 py-1.5 text-right">Qty</th>
                                  <th className="px-3 py-1.5 text-right">Unit Price</th>
                                  <th className="px-3 py-1.5 text-right">Amount</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-border-hairline bg-white">
                                {(selectedTxn?.extracted?.line_items ?? selectedTxn?.extracted?.items)?.filter((item) => item.qty != null).map((item, idx) => (
                                  <tr key={idx}>
                                    <td className="px-3 py-1.5 text-text-main font-medium">{item.description || item.name || item.item || (Object.values(item).find((v) => typeof v === 'string' && v.trim()) as string | undefined) || '—'}</td>
                                    <td className="px-3 py-1.5 text-right font-mono text-text-muted tabular-nums">{item.qty ?? '—'}</td>
                                    <td className="px-3 py-1.5 text-right font-mono text-text-muted tabular-nums">{item.unit_price != null ? item.unit_price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—'}</td>
                                    <td className="px-3 py-1.5 text-right font-mono text-text-main font-semibold tabular-nums">{item.amount != null ? item.amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—'}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        ) : null}
                        {/* Grand Total Full Width Highlight */}
                        <div className="mt-3.5 p-3 rounded-btn bg-canvas-bg border border-border-hairline flex items-center justify-between">
                          <div>
                            <span className="text-[11px] font-mono text-text-muted uppercase tracking-wider block">Validated Grand Total</span>
                            <span className="font-headline-sm text-sm font-bold text-navy-primary">Total Payable to Vendor</span>
                          </div>
                          <div className="text-right">
                            <span className="font-mono text-base font-bold text-navy-primary tabular-nums">{selectedTxn?.recorded_sum != null ? `LKR ${selectedTxn.recorded_sum.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "—"}</span>
                            <span className="text-[10px] text-sem-success font-mono font-medium block">Exact Line Item Summation</span>
                          </div>
                        </div>
                      </div>
                      {/* PROCESSING AUDIT TIMELINE */}
                      <div>
                        <div className="flex items-center justify-between mb-2 pb-1 border-b border-border-hairline">
                          <span className="font-label-md text-xs font-bold uppercase tracking-wider text-text-muted font-mono">Telemetry &amp; Latency Audit</span>
                          <span className="text-[11px] font-mono text-text-muted">
                            Total: {selectedDoc?.telemetry ? `${selectedDoc.telemetry.total_seconds.toFixed(2)}s` : '—'}
                          </span>
                        </div>
                        <div className="space-y-1.5 text-[11px] font-mono">
                          {selectedDoc?.telemetry?.steps?.length ? (
                            selectedDoc.telemetry.steps.map((step) => (
                              <div key={step.label} className="flex justify-between text-text-muted">
                                <span>{step.label}:</span>
                                <span className="text-text-main">
                                  {new Date(step.timestamp).toLocaleString(undefined, {
                                    day: '2-digit',
                                    month: 'short',
                                    year: 'numeric',
                                    hour: '2-digit',
                                    minute: '2-digit',
                                    second: '2-digit',
                                  })}
                                  {step.duration_seconds != null && (
                                    <> <strong className="text-accent-cobalt font-semibold">({step.duration_seconds.toFixed(2)}s)</strong></>
                                  )}
                                </span>
                              </div>
                            ))
                          ) : (
                            <div className="text-text-muted">No telemetry recorded for this document.</div>
                          )}
                        </div>
                      </div>
                    </div>
                    {/* Bottom Operational Action Buttons */}
                    <div className="pt-4 border-t border-border-hairline flex items-center justify-between gap-3"><button className="px-3 py-1.5 bg-white border border-border-hairline hover:border-slate-300 hover:bg-[#F5F6F8] text-text-main font-medium text-xs rounded-[6px] transition-colors shadow-xs" type="button">Save Field Changes</button><div className="flex items-center gap-2">{(selectedTxn?.status === 'calc_error' || (selectedTxn?.problems?.length ?? 0) > 0) && (<a className="px-3 py-1.5 bg-sem-critical hover:bg-[#a63939] text-white border border-red-700/60 rounded-[6px] font-medium text-xs transition-colors shadow-xs inline-flex items-center gap-1.5" href="/finsight_ai_transactions_financial_validation_executive_precision">Correct Document</a>)}<button className="px-3 py-1.5 bg-[#B7791F]/5 hover:bg-[#B7791F]/10 text-[#B7791F] border border-[#B7791F]/30 hover:border-[#B7791F]/50 rounded-[6px] font-medium text-xs transition-colors shadow-xs" type="button">Flag Discrepancy</button><button className="px-3.5 py-1.5 bg-accent-cobalt hover:bg-accent-cobalt-hover text-white border border-blue-700/60 rounded-[6px] font-medium text-xs transition-all shadow-xs inline-flex items-center gap-1.5 active:scale-[0.99]" type="button"><svg className="lucide lucide-check text-white" fill="none" height="13" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.5" viewBox="0 0 24 24" width="13" xmlns="http://www.w3.org/2000/svg"><path d="M20 6 9 17l-5-5"></path></svg><span>Approve &amp; Post to Transactions</span></button></div></div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
        </main>
      </div>
      {/* INTERACTIVE SCRIPTS */}

    </div>
  )
}
