/**
 * A step's result as the operator reads it. Hermes' terminal tool answers JSON (`{"output", "exit_code", "error"}`):
 * show the output, then the exit code when it failed and the error when there is one. Other JSON is indented; text
 * stays as it is.
 */
export function readableResult(result: string | null | undefined): string {
  const text = result ?? ''
  const trimmed = text.trim()
  if (!trimmed.startsWith('{') && !trimmed.startsWith('[')) return text
  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch {
    return text // cut short (results are at most 500 chars) or not JSON after all
  }
  if (parsed && typeof parsed === 'object' && !Array.isArray(parsed) && typeof (parsed as { output?: unknown }).output === 'string') {
    const { output, exit_code: code, error } = parsed as { output: string; exit_code?: unknown; error?: unknown }
    const lines = [output.replace(/\s+$/, '')]
    if (typeof code === 'number' && code !== 0) lines.push(`(exit code ${code})`)
    if (typeof error === 'string' && error.trim()) lines.push(`Error: ${error.trim()}`)
    return lines.filter(Boolean).join('\n')
  }
  return JSON.stringify(parsed, null, 2)
}
