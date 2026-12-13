import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { ReminderSetting } from '../src/ReminderSetting';

const { fetchReminder, saveReminder, removeReminder, unsupportedReason } = vi.hoisted(() => ({
  fetchReminder: vi.fn(),
  saveReminder: vi.fn(),
  removeReminder: vi.fn(),
  unsupportedReason: vi.fn(),
}));
vi.mock('../src/reminder', () => ({
  fetchReminder,
  saveReminder,
  removeReminder,
  unsupportedReason,
}));

const OFF = { available: true, public_key: 'BKey', reminder: null };
const ON = {
  available: true,
  public_key: 'BKey',
  reminder: { at: '07:30', quiet_from: '22:00', quiet_to: '08:00', tz: 'Europe/London' },
};

beforeEach(() => {
  vi.clearAllMocks();
  unsupportedReason.mockReturnValue(null);
});

describe('ReminderSetting', () => {
  it('shows nothing on a server that cannot send reminders', async () => {
    fetchReminder.mockResolvedValue({ available: false, public_key: null, reminder: null });
    const { container } = render(<ReminderSetting />);
    await vi.waitFor(() => expect(fetchReminder).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it('is off until turned on, at the chosen time, with quiet hours', async () => {
    fetchReminder.mockResolvedValue(OFF);
    saveReminder.mockResolvedValue(ON);
    const user = userEvent.setup();
    render(<ReminderSetting />);

    const turnOn = await screen.findByRole('button', { name: 'Turn on the reminder' });
    expect(screen.getByText(/Daily reminder\. Off\./)).toBeInTheDocument();
    await user.clear(screen.getByLabelText('At'));
    await user.type(screen.getByLabelText('At'), '07:30');
    await user.click(turnOn);

    expect(saveReminder).toHaveBeenCalledWith('BKey', {
      at: '07:30',
      quiet_from: '22:00',
      quiet_to: '08:00',
    });
    expect(await screen.findByText(/On, at 07:30/)).toBeInTheDocument();
  });

  it('turns off', async () => {
    fetchReminder.mockResolvedValue(ON);
    removeReminder.mockResolvedValue(OFF);
    const user = userEvent.setup();
    render(<ReminderSetting />);

    await user.click(await screen.findByRole('button', { name: 'Turn it off' }));
    expect(removeReminder).toHaveBeenCalled();
    expect(await screen.findByRole('button', { name: 'Turn on the reminder' })).toBeInTheDocument();
  });

  it('says why when this browser cannot, and when permission is refused', async () => {
    fetchReminder.mockResolvedValue(OFF);
    unsupportedReason.mockReturnValue('On an iPhone, add Chess to your Home Screen first.');
    const { unmount } = render(<ReminderSetting />);
    expect(await screen.findByText(/add Chess to your Home Screen/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    unmount();

    unsupportedReason.mockReturnValue(null);
    saveReminder.mockRejectedValue(new Error('Notifications are off for Chess.'));
    const user = userEvent.setup();
    render(<ReminderSetting />);
    await user.click(await screen.findByRole('button', { name: 'Turn on the reminder' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Notifications are off for Chess.');
  });
});
