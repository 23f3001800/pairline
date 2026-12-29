import type { Metadata } from 'next';
import { PricingView } from '@/components/site/pricing-view';

export const metadata: Metadata = {
  title: 'Pricing · Pairline',
  description:
    'Pairline is free in the app. For a phone number, pay a partner in your country at their price.',
};

export default function PricingPage() {
  return <PricingView />;
}
