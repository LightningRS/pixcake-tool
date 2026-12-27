STYLE = """
QWidget {color:#202940; font: 14px "Microsoft YaHei UI"; }
QMainWindow, QStackedWidget {background:#f4f6fb;}
QWidget#sidebar, QListWidget#nav {background:#172035; border:none;}
QLabel#brand {color:white; font-size:20px; font-weight:700;}
QLabel#sideText {color:#b0bfd9; font-size:12px;}
QListWidget#nav::item {padding:13px 16px; border-radius:7px; color:#cbd5eb;}
QListWidget#nav::item:hover {background:#263653;}
QListWidget#nav::item:selected {color:white; background:#4857cc;}
QLabel#heading {font-size:25px; font-weight:700;}
QLabel#section {font-size:15px; font-weight:600;}
QLabel#muted {color:#596681; font-size:13px;}
QLabel#info {color:#1a3f8f; font-size:13px;}
QLineEdit,QComboBox,QPushButton,QListWidget,QTableWidget {
    background:white; border:1px solid #d7ddec; border-radius:7px; padding:8px 12px;
    selection-background-color:#5260d9;selection-color:white;
}
QComboBox {padding-right:24px; min-width:128px;}
QComboBox QAbstractItemView {background:white;}
QPushButton:hover {background:#edf0ff;border-color:#949fea;}
QLineEdit:focus,QComboBox:focus {border-color:#5462dc;}
QPushButton#primary {background:#4857cc; color:white; border-color:#4857cc; padding:10px 22px; font-weight:600;}
QPushButton#primary:hover {background:#3544b5;}
QPushButton#confirmImport {background:#ffda57; color:#382900; border-color:#d5a524; font-weight:600;}
QPushButton#confirmImport:hover {background:#ffca28;}
QPushButton:disabled,QPushButton#primary:disabled {background:#e3e7f2; border-color:#e3e7f2; color:#8792ab;}
QListWidget#gallery {background:transparent; border:0; padding:0; outline:0;}
QProgressBar::chunk {background:#5260d9;}
"""
