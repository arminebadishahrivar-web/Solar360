import './globals.css';
import type { Metadata } from 'next';
import Nav from '@/components/nav';

export const metadata: Metadata = {
  title: 'Solar360',
  description: 'Local monitoring and analysis for a Growatt SPF off-grid system',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen">
        <Nav />
        <main className="mx-auto w-full max-w-[1400px] px-4 sm:px-6 py-6">
          {children}
        </main>
      </body>
    </html>
  );
}
