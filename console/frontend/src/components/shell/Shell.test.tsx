import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router'
import { Shell } from './Shell'
import { SourceDots } from './StatusStrip'
import { mockFetch, renderApp } from '../../test/utils'

function Where() {
  const loc = useLocation()
  return <div data-testid="where">{loc.pathname}</div>
}

describe('Shell', () => {
  it('status strip shows one health dot per source with its state', async () => {
    mockFetch()
    renderApp(<SourceDots />)
    const list = await screen.findByLabelText('Source health')
    await waitFor(() => expect(list.querySelector('[data-source="herdr"]')).toHaveAttribute('data-state', 'down'))
    expect(list.querySelector('[data-source="heartbeat"]')).toHaveAttribute('data-state', 'ok')
    expect(list.querySelector('[data-source="hermes"]')).toHaveAttribute('data-state', 'ok')
    expect(list.querySelector('[data-source="claude_code"]')).toHaveAttribute('data-state', 'ok')
    expect(list.querySelector('[data-source="codex"]')).toHaveAttribute('data-state', 'ok')
    expect(list.querySelectorAll('li')).toHaveLength(5)
  })

  it('keyboard: 1–5 switch views, "/" focuses search, Escape clears it', async () => {
    mockFetch()
    const user = userEvent.setup()
    renderApp(
      <Shell>
        <Routes>
          <Route path="*" element={<Where />} />
        </Routes>
      </Shell>,
      { route: '/map' },
    )
    expect(screen.getByTestId('where')).toHaveTextContent('/map')
    expect(screen.getByRole('navigation', { name: 'Primary' })).toBeInTheDocument()

    await user.keyboard('3')
    expect(screen.getByTestId('where')).toHaveTextContent('/agents')
    await user.keyboard('5')
    expect(screen.getByTestId('where')).toHaveTextContent('/chat')
    await user.keyboard('2')
    expect(screen.getByTestId('where')).toHaveTextContent('/projects')

    await user.keyboard('/')
    const search = screen.getByRole('searchbox', { name: 'Search' })
    expect(search).toHaveFocus()
    await user.keyboard('4')
    // typing into the search box must not switch views
    expect(screen.getByTestId('where')).toHaveTextContent('/projects')
    expect(search).toHaveValue('4')
    await user.keyboard('{Escape}')
    expect(search).toHaveValue('')
  })
})
