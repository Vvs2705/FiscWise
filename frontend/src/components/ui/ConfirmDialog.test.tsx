// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';

afterEach(cleanup);
import { useConfirm } from './ConfirmDialog';

function Harness({ onResult }: { onResult: (ok: boolean) => void }) {
  const { confirm, confirmDialog } = useConfirm();
  return (
    <>
      <button
        type="button"
        onClick={async () =>
          onResult(await confirm({ title: 'Excluir a cobrança?', confirmLabel: 'Excluir', destructive: true }))
        }
      >
        abrir
      </button>
      {confirmDialog}
    </>
  );
}

describe('useConfirm', () => {
  it('resolve true ao confirmar e fecha o diálogo', async () => {
    const results: boolean[] = [];
    render(<Harness onResult={(ok) => results.push(ok)} />);
    fireEvent.click(screen.getByText('abrir'));
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.getByText('Excluir a cobrança?')).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Excluir' }));
    });
    expect(results).toEqual([true]);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('resolve false ao cancelar ou apertar Esc', async () => {
    const results: boolean[] = [];
    render(<Harness onResult={(ok) => results.push(ok)} />);
    fireEvent.click(screen.getByText('abrir'));
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    });
    fireEvent.click(screen.getByText('abrir'));
    await act(async () => {
      fireEvent.keyDown(document, { key: 'Escape' });
    });
    expect(results).toEqual([false, false]);
  });
});
