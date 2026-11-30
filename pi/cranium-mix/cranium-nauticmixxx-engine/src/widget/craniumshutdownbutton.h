#pragma once

#include <QHideEvent>
#include <QPushButton>
#include <QStyle>
#include <QTimer>
#include <QVariant>
#include <functional>
#include <utility>

// The shortcut only confirms intent. The existing settings service owns USB
// teardown and OS shutdown; this widget never executes a power command.
class CraniumShutdownButton final : public QPushButton {
  public:
    CraniumShutdownButton(QWidget* parent, std::function<QString()> refusal,
            std::function<void()> confirmed, std::function<void(QString)> rejected,
            int confirmationMs = 5000)
            : QPushButton(parent),
              m_refusal(std::move(refusal)),
              m_confirmed(std::move(confirmed)),
              m_rejected(std::move(rejected)),
              m_confirmation(new QTimer(this)) {
        setObjectName("CraniumShutdownShortcut");
        setFocusPolicy(Qt::NoFocus);
        setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
        setToolTip("Tap twice to shut down safely. Stop playback and recording first.");
        m_confirmation->setSingleShot(true);
        m_confirmation->setInterval(confirmationMs);
        connect(m_confirmation, &QTimer::timeout, this, [this] { disarm(); });
        connect(this, &QPushButton::clicked, this, [this] {
            const auto error = m_refusal ? m_refusal() : QString();
            if (!error.isEmpty()) {
                disarm();
                if (m_rejected) m_rejected(error);
                return;
            }
            if (property("confirmation").toBool()) {
                disarm();
                if (m_confirmed) m_confirmed();
                return;
            }
            setConfirmation(true);
            m_confirmation->start();
        });
        disarm();
    }

  protected:
    void hideEvent(QHideEvent* event) override {
        disarm(); // Navigation/skin reload must never retain an armed shortcut.
        QPushButton::hideEvent(event);
    }

  private:
    void disarm() {
        m_confirmation->stop();
        setConfirmation(false);
    }
    void setConfirmation(bool armed) {
        setText(armed ? "CONFIRM" : "SHUT DOWN");
        setProperty("confirmation", armed);
        style()->unpolish(this);
        style()->polish(this);
        update();
    }
    std::function<QString()> m_refusal;
    std::function<void()> m_confirmed;
    std::function<void(QString)> m_rejected;
    QTimer* m_confirmation;
};
