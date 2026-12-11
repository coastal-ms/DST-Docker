import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../src/api/client'
import { DockerDirectorSettings, type DirectorSettings } from '../src/pages/commands/DockerDirectorSettings'

vi.mock('../src/api/client', () => ({ api: vi.fn() }))

const initial: DirectorSettings = {
  revision: 'first',
  fields: [{ key: 'IncomingCharacterTransfers', label: 'Incoming character transfers', kind: 'policy' }],
  policies: [{ value: '0', label: 'Default' }, { value: '40', label: 'Accept all incoming' }],
  values: { IncomingCharacterTransfers: '0' },
  restartRequired: false,
}

describe('Docker Director command editors', () => {
  afterEach(() => {
    cleanup()
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
    vi.clearAllMocks()
  })

  it.each([false, true])('stages transfer settings with the current revision (advanced=%s)', async advanced => {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
      configurable: true,
      value(this: HTMLDialogElement) { this.setAttribute('open', '') },
    })
    vi.mocked(api).mockResolvedValue({
      ...initial, revision: 'second', values: { IncomingCharacterTransfers: '40' }, restartRequired: true,
    })
    render(<DockerDirectorSettings initial={initial} advanced={advanced} onClose={vi.fn()} />)
    const field = screen.getByRole(advanced ? 'textbox' : 'combobox')
    fireEvent.change(field, {
      target: { value: advanced ? '[Battlegroup]\nIncomingCharacterTransfers=40' : '40' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('restart the battlegroup'))
    expect(api).toHaveBeenCalledWith('/api/docker/director-settings', expect.objectContaining({
      method: 'PUT', body: JSON.stringify({ revision: 'first', changes: { IncomingCharacterTransfers: '40' } }),
    }))
  })
})
