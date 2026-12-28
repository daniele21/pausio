// Plan §2 «Parole vietate»: scan every rendered screen, dialog and overlay
// (text, aria-label, title, placeholder) for the forbidden words.
import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { FORBIDDEN_WORDS } from './domain/copy';
import { renderStudio } from './test/renderStudio';

const PATTERN = new RegExp(`\\b(${FORBIDDEN_WORDS.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})\\b`, 'i');

function visibleCopy(): string {
  const parts = [document.body.textContent ?? ''];
  for (const el of Array.from(document.body.querySelectorAll('[aria-label], [title], [placeholder]'))) {
    parts.push(el.getAttribute('aria-label') ?? '', el.getAttribute('title') ?? '', el.getAttribute('placeholder') ?? '');
  }
  return parts.join('\n');
}

function expectClean(where: string) {
  const match = visibleCopy().match(PATTERN);
  expect(match ? `${where}: «${match[0]}»` : null).toBeNull();
}

describe('copy', () => {
  it('never shows forbidden words in any step, dialog or overlay', async () => {
    const { user } = renderStudio('/studio?demo=1');
    await screen.findByRole('heading', { name: 'Progetti' });
    expectClean('home');

    for (const [step, question] of [
      ['takes', 'Il materiale è pronto?'],
      ['story', 'Quale storia raccontiamo?'],
      ['cut', 'Che ritmo diamo a ogni storia?'],
      ['look', 'Che aspetto ha?'],
      ['sound', 'Come suona?'],
      ['export', 'Quali video esporti?'],
    ] as const) {
      window.history.pushState(null, '', `/studio?demo=1&project=password-manager&step=${step}`);
      window.dispatchEvent(new PopStateEvent('popstate'));
      await screen.findByRole('heading', { name: question });
      for (const toggle of screen.queryAllByRole('button', { name: /Scartate|Altri dettagli|Controllo qualità/ })) await user.click(toggle);
      expectClean(step);
    }

    for (const node of ['st-a', 'cu-a-nat', 'lk-a-did', 'so-a-did-dyn']) {
      window.history.pushState(null, '', `/studio?demo=1&project=password-manager&step=cut&node=${node}`);
      window.dispatchEvent(new PopStateEvent('popstate'));
      const sheet = await screen.findByRole('dialog', { name: /^Dettaglio:/ });
      await user.click(await within(sheet).findByRole('button', { name: 'Dettagli tecnici' }));
      await within(sheet).findByText('Codice proposta');
      expectClean(`detail ${node}`);
      await user.click(within(sheet).getByRole('button', { name: 'Chiedi una nuova versione al Director' }));
      await screen.findByRole('dialog', { name: 'Chiedi al Director' });
      expectClean(`ask ${node}`);
      await user.keyboard('{Escape}');
      await user.keyboard('{Escape}');
    }

    window.history.pushState(null, '', '/studio?demo=1&project=password-manager&step=export');
    window.dispatchEvent(new PopStateEvent('popstate'));
    await screen.findByRole('heading', { name: 'Quali video esporti?' });
    await user.click(screen.getByRole('button', { name: 'Menu del progetto' }));
    await user.click(screen.getByRole('menuitem', { name: 'Mappa del progetto' }));
    await screen.findByRole('dialog', { name: 'Mappa del progetto' });
    expectClean('map');
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', { name: /^AI Director/ }));
    expectClean('director menu');
  });
});
