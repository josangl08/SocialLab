import type { CarouselSlide } from '../../types';

export const countWords = (text: string): number => {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
};

export const getSlideWarning = (slide: CarouselSlide): string | null => {
  const words = countWords(slide.text);
  if (slide.role === 'cover' && words > 6) {
    return `La portada no debería superar 6 palabras (actual: ${words}).`;
  }
  if (slide.role === 'idea' && words > 25) {
    return `La idea principal no debería superar 25 palabras (actual: ${words}).`;
  }
  return null;
};
