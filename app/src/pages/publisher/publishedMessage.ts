// What a publish toast says: the published name, its version and its format.

type Tr = (fr: string, en: string) => string

/** "Published: <base> v002 (.abc)". The version comes as "v002" or "002", or is unknown. */
export function publishedMessage(tr: Tr, base: string, ext: string, version = ''): string {
  const label = version ? ` v${version.replace(/^v/i, '')}` : ''
  return `${tr('Publié :', 'Published:')} ${base}${label} (${ext})`
}
