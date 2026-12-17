/**
 * src/services/pywebview.js
 *
 * Bridge between the React frontend and the Python AutoCleanAPI exposed
 * by PyWebView as window.pywebview.api.*
 */

export function isPyWebView() {
  return (
    typeof window !== 'undefined' &&
    typeof window.pywebview !== 'undefined' &&
    typeof window.pywebview.api !== 'undefined' &&
    typeof window.pywebview.api.ping === 'function'
  )
}

const READY_TIMEOUT_MS = 8000

function callPython(method, ...args) {
  return new Promise((resolve, reject) => {
    if (isPyWebView()) {
      return resolve(window.pywebview.api[method](...args))
    }

    let timer = null
    const onReady = () => {
      clearTimeout(timer)
      if (typeof window.pywebview?.api?.[method] !== 'function') {
        return reject(new Error(`PyWebView API method "${method}" not found.`))
      }
      resolve(window.pywebview.api[method](...args))
    }

    window.addEventListener('pywebviewready', onReady, { once: true })

    timer = setTimeout(() => {
      window.removeEventListener('pywebviewready', onReady)
      reject(
        new Error(
          `PyWebView not available after ${READY_TIMEOUT_MS} ms. Running in browser?`
        )
      )
    }, READY_TIMEOUT_MS)
  })
}

function browserStub(method, stubData = {}) {
  console.warn(`[pywebview] "${method}" called outside PyWebView — returning mock stub.`)
  return Promise.resolve({
    __stub: true,
    __method: method,
    status: 'browser_stub',
    ...stubData,
  })
}

// ---------------------------------------------------------------------------
// System & Diagnostics
// ---------------------------------------------------------------------------

export function ping() {
  if (!isPyWebView()) {
    return browserStub('ping', {
      message: 'pong (browser mode)',
      app: 'AutoClean Desktop',
      version: '0.1.0',
      python: '3.11 (simulated)',
      platform: navigator.platform,
    })
  }
  return callPython('ping')
}

export function getAppInfo() {
  if (!isPyWebView()) {
    return browserStub('get_app_info', {
      name: 'AutoClean Desktop',
      version: '0.1.0',
      python_version: '3.11.9',
      platform: 'Windows (browser dev)',
    })
  }
  return callPython('get_app_info')
}

export function echo(payload) {
  if (!isPyWebView()) {
    return browserStub('echo', { payload, echoed_at: new Date().toISOString() })
  }
  return callPython('echo', payload)
}

export function getSettings() {
  if (!isPyWebView()) {
    return browserStub('get_settings', {
      status: 'ok',
      groq_model: 'openai/gpt-oss-20b',
      has_groq_api_key: true,
      masked_api_key: 'sk-proj...demo',
    })
  }
  return callPython('get_settings')
}

export function saveSettings(settings) {
  if (!isPyWebView()) {
    return browserStub('save_settings', {
      status: 'success',
      message: 'Settings saved (browser stub)',
      settings,
    })
  }
  return callPython('save_settings', settings)
}

// ---------------------------------------------------------------------------
// File Dialogs
// ---------------------------------------------------------------------------

export function openFileDialog() {
  if (!isPyWebView()) {
    return browserStub('open_file_dialog', {
      path: 'laptopData.csv',
      name: 'laptopData.csv',
      suffix: 'csv',
      size_kb: 142.5,
    })
  }
  return callPython('open_file_dialog')
}

export function saveFileDialog(defaultName = 'cleaned_dataset.csv', fileType = 'csv') {
  if (!isPyWebView()) {
    return browserStub('save_file_dialog', null)
  }
  return callPython('save_file_dialog', defaultName, fileType)
}

// ---------------------------------------------------------------------------
// Dataset Operations
// ---------------------------------------------------------------------------

export function loadDataset(filePath) {
  if (!isPyWebView()) {
    return browserStub('load_dataset', {
      status: 'success',
      file_name: 'laptopData.csv',
      file_path: filePath,
      file_format: 'csv',
      file_size_kb: 142.5,
      row_count: 1303,
      column_count: 12,
      columns: ['Company', 'Product', 'TypeName', 'Inches', 'ScreenResolution', 'Cpu', 'Ram', 'Memory', 'Gpu', 'OpSys', 'Weight', 'Price'],
      preview: [],
    })
  }
  return callPython('load_dataset', filePath)
}

export function loadDatasetUpload(fileName, contentB64) {
  if (!isPyWebView()) {
    return browserStub('load_dataset_upload', {
      status: 'success',
      file_name: fileName,
      file_path: fileName,
      file_format: fileName.split('.').pop() || 'csv',
      file_size_kb: 12.0,
      row_count: 20,
      column_count: 5,
      columns: ['col1', 'col2'],
      preview: [],
    })
  }
  return callPython('load_dataset_upload', fileName, contentB64)
}

export function getDatasetPreview(offset = 0, limit = 50, which = 'original', runId = null) {
  if (!isPyWebView()) {
    return browserStub('get_dataset_preview', {
      columns: ['Company', 'Product', 'TypeName', 'Inches', 'Ram', 'Weight', 'Price'],
      rows: [
        { _row_id: String(offset), Company: 'Apple', Product: 'MacBook Pro', TypeName: 'Ultrabook', Inches: '13.3', Ram: '8GB', Weight: '1.37kg', Price: '1339.69' },
        { _row_id: String(offset + 1), Company: 'Apple', Product: 'Macbook Air', TypeName: 'Ultrabook', Inches: '13.3', Ram: '8GB', Weight: '1.34kg', Price: '898.94' },
      ],
      total_rows: 1303,
      offset,
      limit,
    })
  }
  return callPython('get_dataset_preview', offset, limit, which, runId)
}

export function profileDataset() {
  if (!isPyWebView()) {
    return browserStub('profile_dataset', {
      status: 'success',
      file_name: 'laptopData.csv',
      total_rows: 1303,
      total_columns: 12,
      total_missing_cells: 363,
      missing_cells_pct: 2.32,
      exact_duplicate_rows: 29,
      near_duplicate_rows: 29,
      columns: [],
    })
  }
  return callPython('profile_dataset')
}

// ---------------------------------------------------------------------------
// Recommendations & Asynchronous Background Tasks
// ---------------------------------------------------------------------------

export function generateRecommendations(options = null) {
  if (!isPyWebView()) {
    return browserStub('generate_recommendations', {
      task_id: 'simulated_task',
      status: 'started',
    })
  }
  return callPython('generate_recommendations', options)
}

export function getTaskStatus(taskId) {
  if (!isPyWebView()) {
    return browserStub('get_task_status', {
      status: 'completed',
      result: {
        plan_source: 'fallback',
        recommendations: [],
      },
    })
  }
  return callPython('get_task_status', taskId)
}

export function updateActionStatus(actionId, approved) {
  if (!isPyWebView()) {
    return browserStub('update_action_status', { status: 'success', id: actionId, approved })
  }
  return callPython('update_action_status', actionId, approved)
}

// ---------------------------------------------------------------------------
// Execution, Results & Export
// ---------------------------------------------------------------------------

export function executeCleaning(selectedActionIds = null) {
  if (!isPyWebView()) {
    return browserStub('execute_cleaning', {
      task_id: 'simulated_exec',
      status: 'started',
    })
  }
  return callPython('execute_cleaning', selectedActionIds)
}

export function getCleaningResults() {
  if (!isPyWebView()) {
    return browserStub('get_cleaning_results', {
      status: 'success',
      original_rows: 1303,
      cleaned_rows: 1244,
      rows_removed: 59,
      issues_resolved: 10,
      execution_log: [],
      before_rows: [],
      after_rows: [],
      columns: [],
    })
  }
  return callPython('get_cleaning_results')
}

export function exportDataset(exportType = 'cleaned', targetPath = null, runId = null, fileFormat = 'csv') {
  if (!isPyWebView()) {
    const ext = exportType === 'report' ? 'md' : (fileFormat || 'csv')
    return browserStub('export_dataset', { status: 'success', saved_path: `dataset_${exportType}.${ext}` })
  }
  return callPython('export_dataset', exportType, targetPath, runId, fileFormat)
}

export function getCleaningHistory() {
  if (!isPyWebView()) {
    return browserStub('get_cleaning_history', {
      status: 'success',
      records: [
        {
          id: 'demo_run_1',
          run_id: 'demo_run_1',
          name: 'laptopData.csv',
          type: 'CSV',
          original_rows: 1303,
          cleaned_rows: 1244,
          issues: 10,
          removed_rows: 59,
          status: 'Completed',
          date: 'Dec 03, 2026 18:10',
          report_size_kb: 4.2,
          has_cleaned_file: true,
          has_report: true,
          has_results: true,
        },
        {
          id: 'demo_run_2',
          run_id: 'demo_run_2',
          name: 'student_Unclean_Dataset.csv',
          type: 'CSV',
          original_rows: 95,
          cleaned_rows: 88,
          issues: 9,
          removed_rows: 7,
          status: 'Completed',
          date: 'Dec 02, 2026 14:25',
          report_size_kb: 3.1,
          has_cleaned_file: true,
          has_report: true,
          has_results: true,
        },
      ],
    })
  }
  return callPython('get_cleaning_history')
}

export function getHistoryReport(runId) {
  if (!isPyWebView()) {
    return browserStub('get_history_report', {
      status: 'success',
      run_id: runId,
      file_name: runId === 'demo_run_2' ? 'student_Unclean_Dataset.csv' : 'laptopData.csv',
      date: runId === 'demo_run_2' ? 'Dec 02, 2026 14:25' : 'Dec 03, 2026 18:10',
      is_summary_only: false,
      report_markdown: `# AutoClean Report\n\n- Dataset: ${runId === 'demo_run_2' ? 'student_Unclean_Dataset.csv' : 'laptopData.csv'}\n- Status: Completed\n\n## Summary\nSample report preview in browser mode.`,
    })
  }
  return callPython('get_history_report', runId)
}

export function getHistoryResult(runId) {
  if (!isPyWebView()) {
    return browserStub('get_history_result', {
      status: 'success',
      run_id: runId,
      file_name: runId === 'demo_run_2' ? 'student_Unclean_Dataset.csv' : 'laptopData.csv',
      original_rows: runId === 'demo_run_2' ? 95 : 1303,
      cleaned_rows: runId === 'demo_run_2' ? 88 : 1244,
      rows_removed: runId === 'demo_run_2' ? 7 : 59,
      issues_resolved: runId === 'demo_run_2' ? 9 : 10,
      execution_log: [],
      before_rows: [],
      after_rows: [],
      columns: [],
    })
  }
  return callPython('get_history_result', runId)
}

export function deleteHistoryRun(runId) {
  if (!isPyWebView()) {
    return browserStub('delete_history_run', { status: 'success', deleted_run_id: runId })
  }
  return callPython('delete_history_run', runId)
}

export function clearCleaningHistory() {
  if (!isPyWebView()) {
    return browserStub('clear_cleaning_history', { status: 'success', cleared: true })
  }
  return callPython('clear_cleaning_history')
}
