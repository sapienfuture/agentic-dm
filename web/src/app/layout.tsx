import type { Metadata } from 'next'
import { Geist, Geist_Mono, Literata } from 'next/font/google'
import './globals.css'

const geistSans = Geist({ variable: '--font-geist-sans', subsets: ['latin'] })
const geistMono = Geist_Mono({ variable: '--font-geist-mono', subsets: ['latin'] })

// Literata is a provenance channel: the book's words in the serif, the app's in
// Geist, legible to a reader who cannot use the hues.
const literata = Literata({
  variable: '--font-literata',
  subsets: ['latin'],
  style: ['normal', 'italic'],
})

export const metadata: Metadata = {
  // The product's name, not the lab's: players read this tab.
  title: 'Table',
  description:
    'Run your game from the book, and always know which part is the book.',
}

export default function RootLayout({ children }: LayoutProps<'/'>) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} ${literata.variable} h-full antialiased`}
    >
      {/* Fixed height: the lab scrolls its own regions, so the body must not grow. */}
      <body className="h-full">{children}</body>
    </html>
  )
}
