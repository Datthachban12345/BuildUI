export function surfaceScopeToken(surfaceId: string): string {
  const characters = Array.from(surfaceId || 'surface');
  return characters
    .map((character) => {
      const codePoint = character.codePointAt(0);
      return codePoint === undefined ? '0' : codePoint.toString(16);
    })
    .join('_');
}

export function scopeSurfaceCss(styles: string, scopeToken: string): string {
  return `@scope ([data-a2ui-surface-scope="${scopeToken}"]) {${styles}}`;
}
