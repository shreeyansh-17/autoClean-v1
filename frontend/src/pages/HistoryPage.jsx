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
} from 'lucide-react'
import { useDataset } from '../context/DatasetContext'
import styles from './HistoryPage.module.css'

const PAGE_SIZE = 10

function HistoryPage() {
  const navigate = useNavigate()
  const { historyRecords = [], exportFile, loadHistoryResults } = useDataset()
  const [searchTerm, setSearchTerm] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [page, setPage] = useState(1)
  const [notice, setNotice] = useState(null)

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

  const handleExportRun = async (record, exportType) => {
    setNotice(null)
    try {
      const res = await exportFile(exportType, null, record.run_id || record.id)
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
                      onClick={() => handleExportRun(row, 'cleaned')}
                      disabled={!row.has_cleaned_file}
                      title={row.has_cleaned_file ? 'Download Cleaned Dataset' : 'Not archived for older run'}
                    >
                      <Download size={14} strokeWidth={1.75} />
                    </button>
                    <button
                      className="btn btn-ghost"
                      onClick={() => handleExportRun(row, 'report')}
                      disabled={!row.has_report}
                      title={row.has_report ? 'Download Audit Report (.md)' : 'Not archived for older run'}
                    >
                      <FileText size={14} strokeWidth={1.75} />
                    </button>
                    <button
                      className="btn btn-ghost"
                      onClick={() => handleViewResults(row)}
                      title="View Results"
                    >
                      <Eye size={14} strokeWidth={1.75} />
                    </button>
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
    </div>
  )
}

export default HistoryPage
