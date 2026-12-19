import type { Metadata } from "next";
import { AboutContent } from "../../components/AboutContent";

export const metadata: Metadata = {
  title: "About the research | SkinSense AI",
  description:
    "What SkinSense AI does, how it handles uncertainty, and what it is not.",
};

/**
 * A server component that renders a client child.
 *
 * The page needs two things that cannot live in one file: a `metadata` export,
 * which only a server component may have, and translated copy, which only a
 * client component can read from the i18n context. Splitting it this way keeps
 * the page indexable and the strings translatable; the alternative — dropping
 * the metadata — would make the one public page that explains the product
 * invisible to search.
 */
export default function AboutPage() {
  return <AboutContent />;
}
