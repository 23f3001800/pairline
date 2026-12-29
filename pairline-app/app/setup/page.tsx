import type { Metadata } from 'next';
import { SetupView } from '@/components/app/setup-view';

export const metadata: Metadata = {
  title: 'Set up Pairline',
  description:
    'Choose how your coding agent reaches you: the app, or a phone number from a partner.',
};

export default function SetupPage() {
  return <SetupView />;
}
