import axios from 'axios';

// The API answers most errors with a text in "detail", but a rejected input (422) with a list
// of {loc, msg}. React cannot render that list, so it is turned into one line of text here.
export function getApiError(err: unknown, fallback: string): string {
  if (!axios.isAxiosError(err)) return fallback;
  const detail = err.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((d: { loc?: (string | number)[]; msg: string }) => [d.loc?.slice(1).join('.'), d.msg].filter(Boolean).join(': '))
      .join('. ');
  }
  // nginx has its own limit, and answers with an HTML page
  if (err.response?.status === 413) return 'The file is too large.';
  return fallback;
}
