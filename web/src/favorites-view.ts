// The layout is an account preference, independent of the shared favorites list.
export type FavoritesView = 'list' | 'small' | 'large' | 'grid';
export const DEFAULT_FAVORITES_VIEW: FavoritesView = 'large';

export const FAVORITES_VIEW_OPTIONS: { value: FavoritesView; label: string; description: string }[] = [
  { value: 'list', label: 'List', description: 'One full-width row per favorite' },
  { value: 'small', label: 'Cards (Small)', description: 'Compact horizontal cards' },
  { value: 'large', label: 'Cards (Large)', description: 'Roomier cards with larger text' },
  { value: 'grid', label: 'Grid', description: 'Centered, vertical tiles' },
];

export function normalizeFavoritesView(value: unknown): FavoritesView {
  return FAVORITES_VIEW_OPTIONS.find((option) => option.value === value)?.value ?? DEFAULT_FAVORITES_VIEW;
}
