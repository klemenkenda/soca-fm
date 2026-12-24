import type words from '../../i18n/locales/chat/en.json';

/** Which sentence says why there is no answer. ``error``: the code that our server gives. */
export function failedKey(error: string | null | undefined): 'chat.failed' | `chat.error.${keyof (typeof words)['error']}` {
  switch (error) {
    case 'withheld':
    case 'timeout':
      return `chat.error.${error}`;
    case 'day':
    case 'month':
      return 'chat.error.limit';
    case 'provider':
    case 'no_provider':
      return 'chat.error.provider';
    default:
      return 'chat.failed';
  }
}
