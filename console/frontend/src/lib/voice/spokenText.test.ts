import { describe, expect, it } from 'vitest'
import { spokenText } from './spokenText'

describe('spokenText: what she says out loud', () => {
  it('says a short plain reply as it is', () => {
    expect(spokenText('Your week is clear. Nothing needs you today.')).toBe('Your week is clear. Nothing needs you today.')
  })

  it('drops markdown marks: bold, headings, bullets and quotes', () => {
    expect(spokenText('## Today\n\n- **Call** the bank\n- Send the _invoice_')).toBe('Today. Call the bank. Send the invoice.')
    expect(spokenText('> Keep it *short*\n> and kind')).toBe('Keep it short and kind.')
  })

  it('skips code blocks and says the code is on screen', () => {
    expect(spokenText('Run this:\n\n```bash\nnpm run build\nnpm test\n```\n\nThen tell me.')).toBe('Run this: Then tell me. I put the code on screen.')
  })

  it('says only that the code is on screen when the reply is all code', () => {
    expect(spokenText('```python\nprint("hi")\n```')).toBe('I put the code on screen.')
  })

  it('reads short inline code but skips paths and commands', () => {
    expect(spokenText('Open `notes` first.')).toBe('Open notes first.')
    expect(spokenText('I changed `/srv/app/config/settings.yaml` for you.')).toBe('I changed for you. I put the code on screen.')
  })

  it('skips tables and says a table is on screen', () => {
    const reply = 'Here are the numbers.\n\n| Month | Sales |\n| --- | --- |\n| May | 12 |\n| June | 15 |\n\nJune was better.'
    expect(spokenText(reply)).toBe('Here are the numbers. June was better. I put a table on screen.')
  })

  it('says link text, skips bare links and says a link is on screen', () => {
    expect(spokenText('See [the plan](https://example.com/plan) for details.')).toBe('See the plan for details.')
    expect(spokenText('The form is at https://example.com/form?id=7 today.')).toBe('The form is at today. I put the link on screen.')
  })

  it('stops after three sentences and says the rest is on screen', () => {
    expect(spokenText('One is done. Two is done. Three is done. Four is next. Five is later.')).toBe('One is done. Two is done. Three is done. The rest is on screen.')
  })

  it('stops early when the sentences are long, and cuts one very long sentence at a word', () => {
    const long = `${'words '.repeat(150).trim()}.` // 400 characters end inside a word
    const spoken = spokenText(long)
    expect(spoken).toMatch(/^words( words)+… The rest is on screen\.$/)
    expect(spoken.length).toBeLessThanOrEqual(400 + '… The rest is on screen.'.length)
  })

  it('leaves out emoji and HTML', () => {
    expect(spokenText('All done 🎉 <b>today</b>!')).toBe('All done today!')
  })

  it('says nothing for an empty reply', () => {
    expect(spokenText('   \n\n ')).toBe('')
  })
})
