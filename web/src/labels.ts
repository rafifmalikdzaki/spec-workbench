/** An identifier as a title: `leakage-scenario` reads `Leakage scenario`. */
export const title = (value: string) => {
  const words = value.replaceAll('-', ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}
