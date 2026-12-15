import { Drawer, DrawerContent } from '@/components/ui/Drawer';
import { ClientDetailCockpit } from './ClientDetailCockpit';

interface ClientDetailsDrawerProps {
  clientId: string | null;
  isOpen: boolean;
  onClose: () => void;
}

export function ClientDetailsDrawer({ clientId, isOpen, onClose }: ClientDetailsDrawerProps) {
  return (
    <Drawer open={isOpen} onOpenChange={(open) => !open && onClose()} direction="right">
      <DrawerContent side="right" className="max-w-5xl">
        {clientId && (
          <ClientDetailCockpit clientId={clientId} onClose={onClose} />
        )}
      </DrawerContent>
    </Drawer>
  );
}
