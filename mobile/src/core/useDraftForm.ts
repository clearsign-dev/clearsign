import { useRef, useState } from 'react';
import { ImportError, pickJsonFile } from './importFile';
import { checkText } from './reviewPayload';

export type Draft = {
  label: string;
  limit: number;
  text: string;
  issue: string | null;
};

export function draft(label: string, limit: number, text = ''): Draft {
  checkText(text, limit);
  return { label, limit, text, issue: null };
}

function accept(field: Draft, text: string, emptyMessage?: string): Draft {
  try {
    const next = draft(field.label, field.limit, text);
    return emptyMessage && !text.trim() ? { ...field, issue: emptyMessage } : next;
  } catch (error) {
    // Only checkText's fixed messages are safe to display here.
    return { ...field, issue: error instanceof Error ? error.message : 'Use valid UTF-8 text.' };
  }
}

function blocked(fields: Record<string, Draft>) {
  return Object.values(fields).some(field => field.issue || !field.text.trim());
}

export function useDraftForm<Key extends string, Report>(empty: Record<Key, Draft>) {
  type Fields = Record<Key, Draft>;
  type State = {
    fields: Fields;
    loading?: Key;
    attention?: Key;
    reviewing?: boolean;
    result?: Report;
    error?: string;
  };
  const [state, setState] = useState<State>({ fields: empty });
  // A snapshot also identifies its request. Update synchronously so even a tap
  // queued before React disables the button cannot submit an earlier draft.
  const latest = useRef(state);
  function publish(next: State) {
    // Keep older issues visible, but only reveal the latest failure. A pending
    // read can also fail because another action interrupted it.
    const pending = latest.current.loading;
    if (pending !== undefined && next.fields[pending].issue && next.loading !== pending) {
      next.attention ??= pending;
    }
    latest.current = next;
    setState(next);
    return next;
  }

  // An edit in a different field can supersede a pending read. Dropping its
  // late reply must not silently make the old value eligible for review.
  function currentFields(replacing?: Key): Fields {
    const { fields, loading } = latest.current;
    if (loading === undefined || loading === replacing) return fields;
    return { ...fields, [loading]: { ...fields[loading], issue: 'Replacement interrupted.' } };
  }

  function edit(key: Key, text: string) {
    const fields = currentFields();
    const field = fields[key];
    // Deleting text in the editor is intentional. A controlled input echoing
    // an unchanged value after rejection is not an explicit resolution.
    if (text === field.text && field.issue && !latest.current.loading) return;
    const next = text === field.text ? field : accept(field, text);
    publish({ fields: { ...fields, [key]: next }, attention: next.issue ? key : undefined });
  }

  function keep(key: Key) {
    const field = state.fields[key];
    if (latest.current !== state || !field.issue || !field.text.trim()) return;
    publish({ fields: { ...currentFields(), [key]: { ...field, issue: null } } });
  }

  async function replace(key: Key, clipboard?: () => Promise<string>) {
    const fields = currentFields(key);
    const field = fields[key];
    const ticket = publish({ fields, loading: key });
    let next: Draft;
    try {
      const value = clipboard ? await clipboard() : await pickJsonFile(field.limit);
      if (latest.current !== ticket) return;
      if (typeof value !== 'string') {
        next = { ...field, issue: clipboard ? 'Could not read the clipboard.' : 'File selection canceled.' };
      } else {
        next = accept(field, value, clipboard ? 'The clipboard is empty.' : 'The file is empty.');
      }
    } catch (error) {
      // Never echo native paths, clipboard values or provider errors.
      const issue = clipboard ? 'Could not read the clipboard.'
        : error instanceof ImportError ? error.message : 'Could not read the file. Choose a local JSON file.';
      next = { ...field, issue };
    }
    if (latest.current === ticket) publish({ fields: { ...fields, [key]: next } });
  }

  const busy = state.loading !== undefined || !!state.reviewing;
  const disabled = busy || blocked(state.fields);
  async function submit(run: (fields: Fields) => Promise<Report>, reveal?: () => void, example?: Fields) {
    if (latest.current !== state || (example ? blocked(example) : disabled)) return;
    // Only a deliberate example action can supply a complete fresh pair.
    const fields = example ?? state.fields;
    const ticket = publish({ fields, reviewing: true });
    let outcome: State;
    try {
      outcome = { fields, result: await run(fields) };
    } catch (error) {
      outcome = { fields, error: error instanceof Error ? error.message : 'The review could not be completed.' };
    }
    if (latest.current !== ticket) return;
    publish(outcome);
    if (reveal) requestAnimationFrame(() => {
      if (latest.current === outcome) reveal();
    });
  }

  return {
    ...state, busy, disabled, edit, replace, keep, submit,
    invalidate: () => publish({ fields: currentFields() }),
    reset: (fields = empty) => publish({ fields }),
  };
}
