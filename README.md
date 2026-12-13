# ve-autotune
## Linux (GUI)

```bash
./build_linux.sh            # buduje dist/ve_autotune_gui (jeden plik)
./build_linux.sh --install  # dodatkowo skrót w menu aplikacji i ~/.local/bin
```

Wymaga `python3` 3.11+ z `tkinter` (`sudo apt install python3-tk python3-venv`).
Dostęp do portu szeregowego (USB/UART) wymaga członkostwa w grupie `dialout`:
`sudo usermod -aG dialout $USER` i ponowne zalogowanie. Z modułem Bluetooth
wystarczy sparować go i zbindować do `/dev/rfcomm0` (`sudo rfcomm bind 0 <MAC>`).
