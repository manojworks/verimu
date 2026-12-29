import { Name } from './types';
import { Script } from './view';

export interface Shown {
  text: string;
  script: Script;
  /** The preferred script had no text, so the other one is shown (plan §7.2). */
  fallback: boolean;
}

/**
 * The script rule (music player plan §7.2): the preferred script when the value exists in
 * it, otherwise the other. Never blank, never machine-made text.
 */
export function pick(name: Name | null | undefined, preferred: Script): Shown | null {
  if (!name) return null;
  const other: Script = preferred === 'en' ? 'dn' : 'en';
  const want = clean(name[preferred]);
  if (want) return { text: want, script: preferred, fallback: false };
  const alt = clean(name[other]);
  return alt ? { text: alt, script: other, fallback: true } : null;
}

export function text(name: Name | null | undefined, preferred: Script): string {
  return pick(name, preferred)?.text ?? '';
}

/** The title in the script not shown, for a second line (song page). */
export function otherScript(name: Name | null | undefined, shown: Shown | null): Shown | null {
  if (!name || !shown) return null;
  const s: Script = shown.script === 'en' ? 'dn' : 'en';
  const t = clean(name[s]);
  return t && t !== shown.text ? { text: t, script: s, fallback: false } : null;
}

function clean(s: string | null | undefined): string | null {
  const t = s?.trim();
  return t ? t : null;
}
