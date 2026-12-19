/** Tests for src/pages/SettingsPage/components/ReminderSendersSection.tsx. */

import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  Locale,
  OverdueNotifyReason,
  OverdueSender,
  type SenderHealth,
  type SettingsOut,
  type SettingsUpdate,
} from "../../../../../src/api/generated/model";
import ReminderSendersSection from "../../../../../src/pages/SettingsPage/LendingSettingsPage/components/ReminderSendersSection";
import { renderLocalised } from "../../../../utils";

function makeSettings(overrides: Partial<SettingsOut> = {}): SettingsOut {
  return {
    google_books_enabled: false,
    google_books_api_key_preview: "",
    has_google_books_api_key: false,
    goodreads_lookup_enabled: true,
    default_locale: Locale.en,
    overdue_webhook_enabled: false,
    overdue_webhook_url: "",
    overdue_webhook_secret_preview: "",
    has_overdue_webhook_secret: false,
    overdue_reminder_days: 7,
    overdue_mail_enabled: false,
    overdue_mail_to: "",
    mail_server: "",
    mail_port: "587",
    mail_username: "",
    mail_password_preview: "",
    has_mail_password: false,
    mail_use_tls: true,
    mail_use_ssl: false,
    mail_default_sender: "",
    mail_from_env: [],
    overdue_telegram_enabled: false,
    telegram_bot_token_preview: "",
    has_telegram_bot_token: false,
    telegram_bot_token_from_env: false,
    telegram_chat_id: "",
    telegram_chat_id_from_env: false,
    ...overrides,
  };
}

function renderSection(
  settings: Partial<SettingsOut> = {},
  health: Partial<Record<OverdueSender, SenderHealth>> = {},
) {
  const onSave = vi.fn<(patch: SettingsUpdate) => void>();
  const rendered = renderLocalised(
    <ReminderSendersSection
      settings={makeSettings(settings)}
      isSaving={false}
      onSave={onSave}
      // Empty by default: nothing has run, so no channel draws a line.
      health={health}
    />,
  );
  return { ...rendered, onSave };
}

describe("ReminderSendersSection", () => {
  it("says on the page that private books are left out of the mailbox and the chat", () => {
    // Matched on the sentence rather than on "private books", which now
    // appears twice: the in app channel below carries the opposite note, and
    // that is the pair a reader has to be able to tell apart.
    renderSection();
    expect(
      screen.getByText(
        /left out of them exactly as they are left out of the webhook/i,
      ),
    ).toBeInTheDocument();
  });

  it("switches mail on by itself", () => {
    const { onSave } = renderSection();
    fireEvent.click(screen.getByLabelText("Send the reminder by email"));
    expect(onSave).toHaveBeenCalledWith({ overdue_mail_enabled: true });
  });

  it("switches the patron email on by itself", () => {
    const { onSave } = renderSection();
    fireEvent.click(
      screen.getByLabelText("Email each patron about their own overdue loans"),
    );
    expect(onSave).toHaveBeenCalledWith({ overdue_patron_mail_enabled: true });
  });

  it("switches the ready mail on by its own field", () => {
    const { onSave } = renderSection();
    fireEvent.click(
      screen.getByLabelText(
        "Email each patron when a copy put aside for them is ready",
      ),
    );
    expect(onSave).toHaveBeenCalledWith({ pickup_patron_mail_enabled: true });
  });

  it("saves the days before a copy lapses that its patron is reminded", () => {
    const { onSave } = renderSection({ pickup_lapsing_lead_days: 1 });
    fireEvent.change(
      screen.getByLabelText(
        "Days before a copy goes back to remind the patron",
      ),
      { target: { value: "2" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Save days" }));
    expect(onSave).toHaveBeenCalledWith({ pickup_lapsing_lead_days: 2 });
  });

  it("switches the due soon mail on by its own field", () => {
    const { onSave } = renderSection();
    fireEvent.click(
      screen.getByLabelText("Email each patron before their loans fall due"),
    );
    expect(onSave).toHaveBeenCalledWith({ due_soon_patron_mail_enabled: true });
  });

  it("switches the expiry mail on by its own field", () => {
    const { onSave } = renderSection();
    fireEvent.click(
      screen.getByLabelText("Email each patron before their registration ends"),
    );
    expect(onSave).toHaveBeenCalledWith({ expiry_patron_mail_enabled: true });
  });

  it("saves the days before the due date the patron is emailed", () => {
    const { onSave } = renderSection({ due_soon_days: 3 });
    fireEvent.change(
      screen.getByLabelText("Days before the due date to email the patron"),
      { target: { value: "5" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Save days" }));
    expect(onSave).toHaveBeenCalledWith({ due_soon_days: 5 });
  });

  it("offers no save for more days than the server keeps", () => {
    renderSection({ due_soon_days: 3 });
    fireEvent.change(
      screen.getByLabelText("Days before the due date to email the patron"),
      { target: { value: "31" } },
    );
    expect(screen.queryByRole("button", { name: "Save days" })).toBeNull();
  });

  it("switches Telegram on by itself", () => {
    const { onSave } = renderSection();
    fireEvent.click(
      screen.getByLabelText("Send the reminder to a Telegram chat"),
    );
    expect(onSave).toHaveBeenCalledWith({ overdue_telegram_enabled: true });
  });

  describe("the mail password", () => {
    it("is never rendered in full, only its preview", () => {
      renderSection({
        has_mail_password: true,
        mail_password_preview: "••••••••2345",
      });
      expect(screen.getByText(/••••••••2345/)).toBeInTheDocument();
      expect(screen.getByLabelText("Mail password")).toHaveValue("");
    });

    it("starts as a password field", () => {
      renderSection();
      expect(screen.getByLabelText("Mail password")).toHaveAttribute(
        "type",
        "password",
      );
    });

    it("has a reveal button naming which secret it reveals", () => {
      // Four write only fields on this page. A reveal button announced as
      // "Show" leaves a screen reader user no way to tell which one it is.
      renderSection();
      expect(screen.getByLabelText("Show the mail password")).toBeVisible();
      expect(screen.getByLabelText("Show the bot token")).toBeVisible();
    });

    it("saves what was typed, trimmed, as the mail password", () => {
      const { onSave } = renderSection();
      fireEvent.change(screen.getByLabelText("Mail password"), {
        target: { value: "  typed  " },
      });
      fireEvent.click(screen.getByText("Save password"));
      expect(onSave).toHaveBeenCalledExactlyOnceWith({
        mail_password: "typed",
      });
    });

    it("hides what was revealed once the deployment pins it", () => {
      // The reveal button goes with the pin, so nothing would be left to hide
      // the typed draft if the box stayed in clear.
      const { onSave, rerender } = renderSection();
      fireEvent.change(screen.getByLabelText("Mail password"), {
        target: { value: "typed" },
      });
      fireEvent.click(screen.getByLabelText("Show the mail password"));
      expect(screen.getByLabelText("Mail password")).toHaveAttribute(
        "type",
        "text",
      );

      rerender(
        <ReminderSendersSection
          settings={makeSettings({ mail_from_env: ["mail_password"] })}
          isSaving={false}
          onSave={onSave}
          health={{}}
        />,
      );
      expect(screen.getByLabelText("Mail password")).toHaveAttribute(
        "type",
        "password",
      );
    });

    it("clears with an empty string, which is not the same as leaving it alone", () => {
      const { onSave } = renderSection({ has_mail_password: true });
      fireEvent.click(screen.getByText("Remove stored password"));
      expect(onSave).toHaveBeenCalledWith({ mail_password: "" });
    });

    it("offers no clear button when nothing is stored", () => {
      renderSection();
      expect(screen.queryByText("Remove stored password")).toBeNull();
    });

    it("says it must be entered again when no key opens it, and offers to clear it", () => {
      // Clearing needs no key, and is what lets a new key be made once the
      // recovery phrase is lost.
      const { onSave } = renderSection({
        unreadable_secrets: ["mail_password"],
      });
      expect(
        screen.getByText(/stored under a different encryption key/i),
      ).toBeInTheDocument();
      fireEvent.click(screen.getByText("Remove stored password"));
      expect(onSave).toHaveBeenCalledWith({ mail_password: "" });
    });

    it("says nothing about a key when the bot token is the one no key opens", () => {
      renderSection({ unreadable_secrets: ["telegram_bot_token"] });
      expect(screen.queryByText("Remove stored password")).toBeNull();
    });
  });

  describe("the bot token", () => {
    it("saves what was typed, trimmed, as the bot token", () => {
      const { onSave } = renderSection();
      fireEvent.change(screen.getByLabelText("Bot token"), {
        target: { value: "  typed  " },
      });
      fireEvent.click(screen.getByText("Save token"));
      expect(onSave).toHaveBeenCalledExactlyOnceWith({
        telegram_bot_token: "typed",
      });
    });
  });

  describe("encryption", () => {
    it("is one choice, so a configuration the server refuses cannot be clicked", () => {
      // STARTTLS and implicit TLS are two protocols on one socket, and the
      // server refuses both at once. Radio buttons make that unreachable.
      renderSection();
      const options = screen.getAllByRole("radio");
      expect(options).toHaveLength(3);
      expect(
        options.filter((option) => (option as HTMLInputElement).checked),
      ).toHaveLength(1);
    });

    it("sends the pair the server stores, never both true", () => {
      const { onSave } = renderSection();
      fireEvent.click(screen.getByLabelText("TLS"));
      expect(onSave).toHaveBeenCalledWith({
        mail_use_tls: false,
        mail_use_ssl: true,
      });
    });

    it("offers no way to switch certificate checking off", () => {
      // There is no such setting on the server, so a control here would be a
      // lie about what the app can do.
      renderSection();
      expect(screen.queryByText(/certificate/i)).not.toHaveAttribute("type");
      expect(
        screen.getByText(/Certificates and host names are always checked/),
      ).toBeInTheDocument();
    });
  });

  it("saves every mail field, trimmed, when the deployment pins none", () => {
    const { onSave } = renderSection();
    fireEvent.change(screen.getByLabelText("Mail server"), {
      target: { value: " smtp.example.org " },
    });
    fireEvent.click(screen.getByText("Save mail settings"));

    expect(onSave).toHaveBeenCalledWith({
      overdue_mail_to: "",
      mail_server: "smtp.example.org",
      mail_port: "587",
      mail_username: "",
      mail_default_sender: "",
    });
  });

  describe("a setting the deployment pinned", () => {
    it("is shown, not editable, and says so", () => {
      renderSection({
        mail_server: "smtp.deployment.test",
        mail_from_env: ["mail_server"],
      });
      expect(screen.getByLabelText("Mail server")).toBeDisabled();
      expect(screen.getByText(/mail_server/)).toBeInTheDocument();
    });

    it("leaves the unpinned fields editable", () => {
      renderSection({ mail_from_env: ["mail_server"] });
      expect(screen.getByLabelText("Mail username")).not.toBeDisabled();
    });

    it("is left out of the patch, so the save cannot 409", () => {
      const { onSave } = renderSection({ mail_from_env: ["mail_server"] });
      fireEvent.change(screen.getByLabelText("Mail username"), {
        target: { value: "library" },
      });
      fireEvent.click(screen.getByText("Save mail settings"));

      expect(onSave).toHaveBeenCalledTimes(1);
      const patch = onSave.mock.calls[0]?.[0] as Record<string, unknown>;
      expect(patch).not.toHaveProperty("mail_server");
      expect(patch).toHaveProperty("mail_username", "library");
    });

    it("leaves out each of the four it can pin, and sends the recipient alone", () => {
      const { onSave } = renderSection({
        mail_from_env: [
          "mail_server",
          "mail_port",
          "mail_username",
          "mail_default_sender",
        ],
      });
      fireEvent.change(screen.getByLabelText("Send reminders to"), {
        target: { value: " house@example.org " },
      });
      fireEvent.click(screen.getByText("Save mail settings"));

      expect(onSave).toHaveBeenCalledWith({
        overdue_mail_to: "house@example.org",
      });
    });

    it("offers no save and no reveal for a pinned password", () => {
      // The box is disabled and empty, so a reveal would unmask nothing.
      renderSection({ mail_from_env: ["mail_password"] });
      expect(screen.queryByText("Save password")).toBeNull();
      expect(screen.queryByLabelText("Show the mail password")).toBeNull();
    });

    it("offers no save and no reveal for a pinned bot token", () => {
      renderSection({ telegram_bot_token_from_env: true });
      expect(screen.queryByText("Save token")).toBeNull();
      expect(screen.queryByLabelText("Show the bot token")).toBeNull();
    });
  });

  describe("the chat id", () => {
    it("is shown in full, unlike the token beside it", () => {
      // The same asymmetry the webhook URL has: a destination nobody can read
      // back is a destination nobody can proofread.
      renderSection({ telegram_chat_id: "-1001234567890" });
      expect(screen.getByLabelText("Chat id")).toHaveValue("-1001234567890");
    });

    it("saves only once it has been edited", () => {
      const { onSave } = renderSection();
      expect(screen.queryByText("Save chat id")).toBeNull();

      fireEvent.change(screen.getByLabelText("Chat id"), {
        target: { value: "-100999" },
      });
      fireEvent.click(screen.getByText("Save chat id"));
      expect(onSave).toHaveBeenCalledWith({ telegram_chat_id: "-100999" });
    });
  });

  it("does not offer a Telegram host field", () => {
    // The host is a constant on the server, and that is the one property this
    // channel has that the webhook does not. A field here would give it away.
    renderSection();
    expect(screen.queryByText(/api\.telegram\.org/)).toBeNull();
  });
});

describe("the in app channel", () => {
  it("offers it first, above the channels that need setting up", () => {
    // It is the one that needs nothing obtained first, which is why it ships
    // switched on and why it heads the list rather than trailing it.
    renderSection();

    // A real checkbox under the styled track, which is what makes it reachable
    // by keyboard, so that is the role to ask for.
    const switches = screen.getAllByRole("checkbox");
    expect(switches[0]).toHaveAccessibleName("Show overdue loans in the app");
  });

  it("shows it as on when the settings say so", () => {
    renderSection({ overdue_in_app_enabled: true });

    expect(
      screen.getByLabelText("Show overdue loans in the app"),
    ).toBeChecked();
  });

  it("switches it off through the settings record", () => {
    const { onSave } = renderSection({ overdue_in_app_enabled: true });

    fireEvent.click(screen.getByLabelText("Show overdue loans in the app"));

    expect(onSave).toHaveBeenCalledWith({ overdue_in_app_enabled: false });
  });

  it("says that this is the one channel private books reach", () => {
    // The note above it says private books are left out of every channel,
    // which is true of the ones that go to a mailbox or a chat and not of this
    // one. An unqualified rule beside an exception is how a reader concludes
    // the app is lying about one of them.
    renderSection();

    expect(
      screen.getByText(/including their own private books/i),
    ).toBeInTheDocument();
  });

  it("draws each channel's standing record under its own switch", () => {
    renderSection(
      { overdue_telegram_enabled: true },
      {
        telegram: {
          sender: OverdueSender.telegram,
          sent: false,
          broken: true,
          reason: OverdueNotifyReason.misconfigured,
          failing_since: "2026-08-20T09:00:00Z",
          last_run_at: "2026-08-26T09:00:00Z",
          failures: 9,
        },
      },
    );

    // The 20th at 09:00 UTC is the 19th where the suite is, pinned in
    // `tests/setup.ts`.
    expect(
      screen.getByText(/not working since august 19, 2026/i),
    ).toBeInTheDocument();
  });
});

describe("each patron notice draws its own health line", () => {
  // Owner, Q253: the ready, the lapsing and the due soon mail each have a
  // standing record, like the overdue notice above them, and so does the
  // automatic renewal digest (ticket 854).
  it.each([
    OverdueSender.pickup_ready,
    OverdueSender.pickup_lapsing,
    OverdueSender.due_soon,
    OverdueSender.auto_renewal,
  ])("draws the %s record", (sender) => {
    renderSection(
      { pickup_patron_mail_enabled: true, due_soon_patron_mail_enabled: true },
      {
        [sender]: {
          sender,
          sent: false,
          broken: true,
          reason: OverdueNotifyReason.no_address,
          failing_since: "2026-08-20T09:00:00Z",
          last_run_at: "2026-08-26T09:00:00Z",
          failures: 3,
        },
      },
    );

    expect(
      screen.getByText(/not working since august 19, 2026/i),
    ).toBeInTheDocument();
  });
});

describe("the in app channel draws no health line", () => {
  it("says nothing about a channel that cannot fail", () => {
    // It hands the digest to nobody, so its recorded outcome is never a
    // failure and a line for it could only ever read "working": a reassurance
    // about a delivery nothing checked.
    renderSection(
      { overdue_in_app_enabled: true },
      {
        in_app: {
          sender: OverdueSender.in_app,
          sent: true,
          last_run_at: "2026-08-27T09:00:00Z",
        },
      },
    );

    expect(
      screen.queryByText(/working\. last run on/i),
    ).not.toBeInTheDocument();
  });
});
