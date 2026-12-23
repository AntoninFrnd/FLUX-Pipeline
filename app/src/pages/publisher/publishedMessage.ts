// What a publish toast says: the published name, its version and its format.

type Tr = (fr: string, en: string) => string

/** "Published: <base> v002 (.abc)", a FLUX name without its project, which the page already shows.
 *  The version comes as "v002" or "002", or is unknown. */
export function publishedMessage(tr: Tr, base: string, ext: string, version = ''): string {
  const label = version ? ` v${version.replace(/^v/i, '')}` : ''
  const parts = base.split('_')
  const name = parts.length >= 5 ? parts.slice(1).join('_') : base
  return `${tr('Publié :', 'Published:')} ${name}${label} (${ext})`
}
