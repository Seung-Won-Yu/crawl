import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import {
  initializeDashboardData,
  initializeStats,
  markLoadFailed,
  type DashboardData,
  type Stats,
} from './lib/companies'
import { dashboardDataUrl, isStaticDataMode, statsUrl } from './lib/data-source'

// 정적 빌드는 전체 데이터를 한 번에 받지만, API 모드는 집계만 먼저 받고
// 목록은 화면에서 페이지 단위로 가져온다 (기업 수가 70만까지 늘기 때문).
async function bootstrap() {
  try {
    const url = isStaticDataMode ? dashboardDataUrl() : statsUrl()
    const response = await fetch(url, { headers: { Accept: 'application/json' } })
    if (!response.ok) throw new Error(`Dashboard API returned ${response.status}`)
    const payload = await response.json()
    if (isStaticDataMode) initializeDashboardData(payload as DashboardData)
    else initializeStats(payload as Stats)
  } catch (error) {
    console.error('Failed to load dashboard data', error)
    initializeDashboardData({})
    markLoadFailed()
  }

  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

void bootstrap()
