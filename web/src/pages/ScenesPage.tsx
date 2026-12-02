import { ScenesMenu } from '../components/ScenesMenu';
import { PageTitle } from '../components/ui';

export function ScenesPage() {
  return <>
    <PageTitle title="Scenes" subtitle="Save and recall lighting states across multiple lights and groups, or run custom patterns." />
    <div className="mt-6 max-w-2xl"><ScenesMenu /></div>
  </>;
}
