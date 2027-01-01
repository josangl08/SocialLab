import a1 from '../../assets/placeholders/art-1.svg';
import a2 from '../../assets/placeholders/art-2.svg';
import a3 from '../../assets/placeholders/art-3.svg';
import a4 from '../../assets/placeholders/art-4.svg';
import a5 from '../../assets/placeholders/art-5.svg';
import a6 from '../../assets/placeholders/art-6.svg';

/** Paisajes dibujados del boceto: se ven mientras llega la foto real. */
export const PLACEHOLDER_ART = [a1, a2, a3, a4, a5, a6];

export const randomArtIndex = () => Math.floor(Math.random() * PLACEHOLDER_ART.length);
