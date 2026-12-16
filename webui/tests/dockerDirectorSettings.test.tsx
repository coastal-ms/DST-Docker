import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DockerDirectorYaml } from '../src/pages/commands/DockerDirectorYaml'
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
  beforeEach(() => {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
      configurable: true,
      value(this: HTMLDialogElement) { this.setAttribute('open', '') },
    })
  })

  afterEach(() => {
    cleanup()
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
    vi.clearAllMocks()
  })

  it('stages transfer settings with the current revision', async () => {
    vi.mocked(api).mockResolvedValue({
      ...initial, revision: 'second', values: { IncomingCharacterTransfers: '40' }, restartRequired: true,
    })
    render(<DockerDirectorSettings initial={initial} onClose={vi.fn()} />)
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '40' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('restart the battlegroup'))
    expect(api).toHaveBeenCalledWith('/api/docker/director-settings', expect.objectContaining({
      method: 'PUT', body: JSON.stringify({ revision: 'first', changes: { IncomingCharacterTransfers: '40' } }),
    }))
  })

  it('stages the full Director YAML through its own endpoint', async () => {
    const original = [
      '# DST Director revision first',
      'kind: BattleGroup',
      'spec:',
      '  utilities:',
      '    director:',
      '      spec:',
      '        configFiles:',
      '          files:',
      '            director.ini: |',
      '              [battlegroup]',
      '              DbFetchInterval=1000',
      '',
    ].join('\n')
    const draft = original.replace('DbFetchInterval=1000', 'DbFetchInterval=1250')
    vi.mocked(api).mockResolvedValue({
      yaml: draft.replace('revision first', 'revision second'), revision: 'second', restartRequired: true,
    })
    render(<DockerDirectorYaml initial={{ yaml: original, revision: 'first', restartRequired: false }} onClose={vi.fn()} />)
    fireEvent.change(screen.getByRole('textbox', { name: 'Director configuration' }), { target: { value: draft } })
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('restart the battlegroup'))
    expect(api).toHaveBeenCalledExactlyOnceWith('/api/docker/director-yaml', {
      method: 'PUT', body: expect.any(String),
    })
    expect(JSON.parse(String(vi.mocked(api).mock.calls[0][1]?.body))).toEqual({ revision: 'first', yaml: draft })
  })
})
