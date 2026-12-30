"""Draw the report architecture from the implemented M24 component boundary."""
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def main():
    """Produce a conceptual diagram, not a hardware photograph or screenshot."""
    output = Path(__file__).resolve().parents[1] / 'report/figures'
    fig, ax = plt.subplots(figsize=(12, 6))
    ax.set(xlim=(0, 1), ylim=(0, 1))
    ax.axis('off')
    boxes = [( .16, .64, 'Pico W + BMP280\nValidate / filter / hysteresis\nLocal on-board LED'),
             (.16, .28, 'Pico publisher\nB0 / D1 / D2 / D3\nQoS 0'),
             (.50, .28, 'Trusted PC: Mosquitto\nTLS server termination\nReads MQTT plaintext'),
             (.84, .28, 'Trusted PC subscriber\nSeparate TLS client\nPrivate receipt logs'),
             (.50, .73, 'PC-interface capture\nWhitelisted numeric features\nFrozen metadata attacker'),
             (.84, .73, 'Privileged evaluator\nCommitted predictions\nPrivate labels / cost analysis')]
    for x, y, label in boxes:
        ax.text(x, y, label, ha='center', va='center', fontsize=10,
                bbox=dict(boxstyle='round,pad=.6', facecolor='#edf3f8', edgecolor='#28455c'))
    for a, b, label in [((.16,.54),(.16,.39),'Reading / transition'),
                         ((.27,.28),(.37,.28),'Wi-Fi / LAN\nMQTT over TLS'),
                         ((.63,.28),(.72,.28),'TLS'),
                         ((.50,.39),(.50,.62),'Encrypted flow metadata'),
                         ((.64,.73),(.70,.73),'Predictions'),
                         ((.84,.39),(.84,.62),'Receipts; not model inputs')]:
        ax.annotate('', xy=b, xytext=a, arrowprops=dict(arrowstyle='->', color='#28455c'))
        mx, my = (a[0]+b[0])/2, (a[1]+b[1])/2
        ax.text(mx + (.015 if a[0]==b[0] else 0), my + (.065 if a[1]==b[1] else 0),
                label, fontsize=8, ha='left' if a[0]==b[0] else 'center', va='center')
    ax.plot([.16,.16,.84], [.75,.94,.94], linestyle=':', color='#a34d25')
    ax.annotate('', xy=(.84,.84), xytext=(.84,.94),
                arrowprops=dict(arrowstyle='->', linestyle=':', color='#a34d25'))
    ax.text(.5,.96,'USB control/events and private truth: never attacker prediction inputs',
            fontsize=9, ha='center', color='#a34d25')
    ax.text(.5,.04,'Conceptual architecture: PC capture is an on-path proxy, not a wireless-channel monitor.',
            fontsize=10, ha='center')
    fig.tight_layout()
    fig.savefig(output / 'architecture.png', dpi=160, metadata={'Software':'IoT Group 3'})
    fig.savefig(output / 'architecture.svg', metadata={'Date':None,'Creator':'IoT Group 3'})
    plt.close(fig)


if __name__ == '__main__':
    main()
