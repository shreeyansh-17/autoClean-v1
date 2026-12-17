import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  Search,
  Download,
  Eye,
  FileText,
  FileSpreadsheet,
  FileCode,
  ChevronLeft,
  ChevronRight,
  Filter,
  Trash2,
  X,
} from 'lucide-react'
import { useDataset } from '../context/DatasetContext'
import { getHistoryReport } from '../services/pywebview'
import styles from './HistoryPage.module.css'

const PAGE_SIZE = 10

function HistoryPage() {
  const navigate = useNavigate()
  const { historyRecords = [], exportFile, loadHistoryResults, deleteHistoryItem, clearAllHistory } = useDataset()
  const [searchTerm, setSearchTerm] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [page, setPage] = useState(1)
  const [notice, setNotice] = useState(null)
  const [reportModal, setReportModal] = useState(null)
  const [confirmClearAll, setConfirmClearAll] = useState(false)
  const [confirmDeleteId, setConfirmDeleteId] = useState(null)

  const handleViewReport = async (record) => {
    setNotice(null)
    const targetId = record.run_id || record.id
    try {
      const res = await getHistoryReport(String(targetId))
      if (res?.status === 'success') {
        setReportModal({
          record,
          fileName: res.file_name || record.name,
          date: res.date || record.date,
          markdown: res.report_markdown || '',
          isSummaryOnly: Boolean(res.is_summary_only),
        })
      } else {
        setNotice({ type: 'error', text: res?.message || 'Could not load report.' })
      }
    } catch (err) {
      setNotice({ type: 'error', text: err.message })
    }
  }

  const filtered = historyRecords.filter((item) => {
    const name = (item.name || '').toLowerCase()
    const matchesSearch = name.includes(searchTerm.toLowerCase())
    const matchesStatus =
      statusFilter === 'all' ||
      (item.status && item.status.toLowerCase() === statusFilter.toLowerCase())
    return matchesSearch && matchesStatus
  })

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const pageItems = filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE)

  const handleExportRun = async (record, exportType, fileFormat = 'csv') => {
    setNotice(null)
    try {
      const res = await exportFile(exportType, null, record.run_id || record.id, fileFormat)
      if (res?.status === 'success') {
        setNotice({ type: 'success', text: `Exported to: ${res.saved_path}` })
        setTimeout(() => setNotice(null), 5000)
      } else if (res?.status === 'error') {
        setNotice({ type: 'error', text: res.message || 'Export failed.' })
      }
    } catch (err) {
      setNotice({ type: 'error', text: err.message })
    }
  }

  const handleDeleteRun = async (record) => {
    const targetId = String(record.run_id || record.id)
    setNotice(null)
    try {
      const res = await deleteHistoryItem(targetId)
      setConfirmDeleteId(null)
      if (res?.status === 'success') {
        setNotice({ type: 'success', text: `Deleted run '${record.name}' and cleaned up archived files.` })
        setTimeout(() => setNotice(null), 4000)
      } else {
        setNotice({ type: 'error', text: res?.message || 'Failed to delete run.' })
      }
    } catch (err) {
      setNotice({ type: 'error', text: err.message })
    }
  }

  const handleClearAll = async () => {
    setNotice(null)
    try {
      const res = await clearAllHistory()
      setConfirmClearAll(false)
      if (res?.status === 'success') {
        setNotice({ type: 'success', text: 'Cleared all cleaning history and archived run folders.' })
        setTimeout(() => setNotice(null), 4000)
      } else {
        setNotice({ type: 'error', text: res?.message || 'Failed to clear history.' })
      }
    } catch (err) {
      setNotice({ type: 'error', text: err.message })
    }
  }

  const handleViewResults = async (record) => {
    setNotice(null)
    const targetId = record.run_id || record.id
    if (targetId) {
      const res = await loadHistoryResults(targetId)
      if (res?.status === 'success') {
        navigate('/results')
        return
      }
    }
    setNotice({
      type: 'error',
      text: 'Could not load results for this run.',
    })
  }

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <h1 className={styles.title}>Cleaning History</h1>
        <p className={styles.subtitle}>
          Track past dataset transformations, audit logs, and download historical cleaning artifacts.
        </p>
      </header>

      {/* Filter and Search Bar */}
      <div className={styles.topBar}>
        <div className={styles.searchWrapper}>
          <Search size={15} strokeWidth={1.75} className={styles.searchIcon} />
          <input
            type="text"
            placeholder="Search datasets by filename..."
            value={searchTerm}
            onChange={(e) => {
              setSearchTerm(e.target.value)
              setPage(1)
            }}
            className={styles.searchInput}
          />
        </div>

        <div className={styles.filterGroup}>
          <Filter size={15} strokeWidth={1.75} color="var(--text-muted)" />
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value)
              setPage(1)
            }}
            className={styles.statusSelect}
          >
            <option value="all">All Statuses</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
            <option value="processing">Processing</option>
          </select>

          {historyRecords.length > 0 && !confirmClearAll && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setConfirmClearAll(true)}
              style={{ color: 'var(--accent-red)' }}
              title="Delete all history records and archived run folders"
            >
              <Trash2 size={14} strokeWidth={1.75} />
              Clear History
            </button>
          )}
          {confirmClearAll && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <button
                type="button"
                className="btn btn-primary"
                style={{ background: 'var(--accent-red)', borderColor: 'var(--accent-red)' }}
                onClick={handleClearAll}
              >
                Confirm Clear All
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setConfirmClearAll(false)}
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      </div>

      {notice && (
        <div
          className="card"
          style={{
            padding: '10px 14px',
            fontSize: 13,
            color: notice.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
            borderColor: notice.type === 'success' ? 'var(--accent-green)' : 'var(--accent-red)',
          }}
        >
          {notice.text}
        </div>
      )}

      {/* Table Card */}
      <div className={['card', styles.tableCard].join(' ')}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th style={{ width: 48 }}>#</th>
              <th>Dataset Name</th>
              <th>Format</th>
              <th>Original Rows</th>
              <th>Cleaned Rows</th>
              <th>Issues Resolved</th>
              <th>Status</th>
              <th>Execution Date</th>
              <th style={{ textAlign: 'right' }}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {pageItems.map((row, idx) => (
              <tr key={row.run_id || `${row.id}-${idx}`}>
                <td style={{ color: 'var(--text-muted)' }}>
                  {(currentPage - 1) * PAGE_SIZE + idx + 1}
                </td>
                <td>
                  <div className={styles.fileNameCell}>
                    {row.type === 'JSON' ? (
                      <FileCode size={15} strokeWidth={1.75} color="var(--accent-purple)" />
                    ) : (
                      <FileSpreadsheet size={15} strokeWidth={1.75} color="var(--accent-blue)" />
                    )}
                    <span>{row.name}</span>
                  </div>
                </td>
                <td>
                  <span
                    className={
                      row.type === 'CSV'
                        ? 'badge badge-blue'
                        : row.type === 'XLSX'
                        ? 'badge badge-green'
                        : 'badge badge-purple'
                    }
                  >
                    {row.type || 'CSV'}
                  </span>
                </td>
                <td>{row.original_rows?.toLocaleString() || '—'}</td>
                <td>{row.cleaned_rows?.toLocaleString() || '—'}</td>
                <td>
                  <span
                    style={{
                      fontWeight: 600,
                      color: row.issues > 0 ? 'var(--text-primary)' : 'var(--text-muted)',
                    }}
                  >
                    {row.issues || 0}
                  </span>
                </td>
                <td>
                  <span className="badge badge-green">
                    {row.status || 'Completed'}
                  </span>
                </td>
                <td style={{ color: 'var(--text-muted)' }}>{row.date}</td>
                <td>
                  <div className={styles.actionsCell}>
                    <button
                      className="btn btn-ghost"
                      onClick={() => handleViewReport(row)}
                      disabled={!row.has_report}
                      title={row.has_report ? 'View Audit Report' : 'No report available for this run'}
                    >
                      <FileText size={14} strokeWidth={1.75} />
                    </button>
                    <button
                      className="btn btn-ghost"
                      onClick={() => handleExportRun(row, 'report', 'md')}
                      disabled={!row.has_report}
                      title={row.has_report ? 'Download Audit Report (.md)' : 'No report available for this run'}
                    >
                      <Download size={14} strokeWidth={1.75} />
                      <span style={{ fontSize: 11 }}>.md</span>
                    </button>
                    {['csv', 'xlsx', 'json'].map((fmt) => (
                      <button
                        key={fmt}
                        className="btn btn-ghost"
                        onClick={() => handleExportRun(row, 'cleaned', fmt)}
                        disabled={!row.has_cleaned_file}
                        title={row.has_cleaned_file ? `Download Cleaned Dataset (.${fmt})` : 'Cleaned file not archived for older run'}
                      >
                        <Download size={13} strokeWidth={1.75} />
                        <span style={{ fontSize: 11 }}>.{fmt}</span>
                      </button>
                    ))}
                    <button
                      className="btn btn-ghost"
                      onClick={() => handleViewResults(row)}
                      title="View Full Results"
                    >
                      <Eye size={14} strokeWidth={1.75} />
                    </button>
                    {confirmDeleteId === String(row.run_id || row.id) ? (
                      <>
                        <button
                          className="btn btn-ghost"
                          style={{ color: 'var(--accent-red)', fontSize: 11, fontWeight: 600 }}
                          onClick={() => handleDeleteRun(row)}
                          title="Confirm delete this run"
                        >
                          Delete
                        </button>
                        <button
                          className="btn btn-ghost"
                          style={{ fontSize: 11 }}
                          onClick={() => setConfirmDeleteId(null)}
                          title="Cancel"
                        >
                          <X size={13} strokeWidth={1.75} />
                        </button>
                      </>
                    ) : (
                      <button
                        className="btn btn-ghost"
                        style={{ color: 'var(--accent-red)' }}
                        onClick={() => setConfirmDeleteId(String(row.run_id || row.id))}
                        title="Delete run and archived files"
                      >
                        <Trash2 size={14} strokeWidth={1.75} />
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {filtered.length === 0 && (
              <tr>
                <td colSpan={9} style={{ textAlign: 'center', padding: '32px', color: 'var(--text-muted)' }}>
                  No historical datasets found.{' '}
                  <Link to="/upload" style={{ color: 'var(--accent-purple)' }}>
                    Upload a dataset to start.
                  </Link>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination Footer */}
      <div className={styles.pagination}>
        <span className={styles.paginationText}>
          Showing {pageItems.length} of {filtered.length} matching records ({historyRecords.length} total)
        </span>
        <div className={styles.paginationControls}>
          <button
            className="btn btn-secondary"
            disabled={currentPage <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
          >
            <ChevronLeft size={14} strokeWidth={1.75} />
          </button>
          <span className="btn btn-primary" style={{ minWidth: 32, justifyContent: 'center' }}>
            {currentPage} / {totalPages}
          </span>
          <button
            className="btn btn-secondary"
            disabled={currentPage >= totalPages}
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
          >
            <ChevronRight size={14} strokeWidth={1.75} />
          </button>
        </div>
      </div>

      {/* Report Viewer Modal */}
      {reportModal && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0, 0, 0, 0.55)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: 24,
          }}
          onClick={() => setReportModal(null)}
        >
          <div
            className="card"
            style={{
              width: '100%',
              maxWidth: 780,
              maxHeight: '82vh',
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              padding: 20,
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
              <div>
                <h3 style={{ fontSize: 16, fontWeight: 600, margin: 0 }}>
                  Audit Report — {reportModal.fileName}
                </h3>
                <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                  {reportModal.date}
                  {reportModal.isSummaryOnly ? ' (Saved summary from older run)' : ''}
                </span>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <button
                  className="btn btn-primary"
                  style={{ fontSize: 12, padding: '6px 12px' }}
                  onClick={() => handleExportRun(reportModal.record, 'report', 'md')}
                >
                  <Download size={14} strokeWidth={1.75} />
                  Download .md
                </button>
                <button
                  className="btn btn-ghost"
                  onClick={() => setReportModal(null)}
                  title="Close"
                >
                  <X size={16} />
                </button>
              </div>
            </div>
            <pre
              style={{
                flex: 1,
                overflowY: 'auto',
                margin: 0,
                padding: 14,
                borderRadius: 8,
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border-subtle)',
                fontSize: 12.5,
                lineHeight: 1.6,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                color: 'var(--text-secondary)',
              }}
            >
              {reportModal.markdown}
            </pre>
          </div>
        </div>
      )}
    </div>
  )
}

export default HistoryPage
