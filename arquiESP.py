import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import serial
import serial.tools.list_ports
import time
import binascii
import threading

# =============================================================================
# PARTE 1: EXTRACCIÓN DE DATOS HEX DEL EXE
# =============================================================================

def buscar_y_cortar_despues_f4(archivo_entrada, archivo_salida, log_callback=None):
    """Extrae datos hexadecimales de un archivo EXE según patrones específicos"""
    try:
        with open(archivo_entrada, 'rb') as f:
            data = f.read()
    except FileNotFoundError:
        error_msg = f"Error: No se pudo encontrar el archivo {archivo_entrada}"
        if log_callback:
            log_callback(error_msg)
        return False
    except Exception as e:
        error_msg = f"Error al leer el archivo: {e}"
        if log_callback:
            log_callback(error_msg)
        return False
    
    # Patrones a buscar
    patron_final = bytes.fromhex('FB 52 03 04')
    patron_inicio = bytes.fromhex('90 90 90 90 90 F4')
    
    # Encontrar todas las ocurrencias del patrón final
    posiciones_final = []
    pos = 0
    while pos < len(data):
        pos = data.find(patron_final, pos)
        if pos == -1:
            break
        posiciones_final.append(pos)
        pos += 1
    
    if not posiciones_final:
        error_msg = "No se encontró el patrón FB 52 03 04"
        if log_callback:
            log_callback(error_msg)
        return False
    
    # Buscar desde la última ocurrencia hacia atrás
    for pos_final in reversed(posiciones_final):
        # Buscar ocurrencias del patrón de inicio antes del patrón final
        pos_inicio = 0
        encontrado = False
        
        while pos_inicio < pos_final:
            pos_inicio = data.find(patron_inicio, pos_inicio)
            if pos_inicio == -1 or pos_inicio >= pos_final:
                break
            
            # Calcular región entre patrones
            inicio_region = pos_inicio + len(patron_inicio)
            fin_region = pos_final
            region = data[inicio_region:fin_region]
            
            # Contar bytes 00 en la región
            count_00 = region.count(b'\x00')
            
            # Verificar condición (entre 0 y 15 bytes 00)
            if 0 <= count_00 <= 15:
                encontrado = True
                break
            
            pos_inicio += 1
        
        # Si se cumplen todas las condiciones, cortar después del F4
        if encontrado:
            # Cortar justo después del F4 (final del patrón de inicio)
            pos_corte = pos_inicio + len(patron_inicio)
            bytes_guardados = data[:pos_corte]
            
            # Aplicar el segundo corte
            bytes_finales = aplicar_segundo_corte(bytes_guardados, log_callback)
            
            # Convertir a hexadecimal con formato legible
            hex_str = bytes_finales.hex()
            hex_formateado = ' '.join(hex_str[i:i+2] for i in range(0, len(hex_str), 2))
            
            # Guardar como texto hexadecimal
            with open(archivo_salida, 'w') as f:
                f.write(hex_formateado)
            
            success_msg = (f"¡Condiciones cumplidas!\n"
                          f"Bytes después del primer corte: {pos_corte}\n"
                          f"Bytes después del segundo corte: {len(bytes_finales)}\n"
                          f"Posición del patrón inicial: 0x{pos_inicio:x}\n"
                          f"Posición del corte (después de F4): 0x{pos_corte:x}\n"
                          f"Bytes 00 entre patrones: {count_00}\n"
                          f"\nPreview de los primeros 100 bytes (hex):\n"
                          f"{hex_formateado[:100]}...")
            
            if log_callback:
                log_callback(success_msg)
            return True
    
    error_msg = "No se encontró ninguna ocurrencia que cumpla todas las condiciones"
    if log_callback:
        log_callback(error_msg)
    return False

def aplicar_segundo_corte(data, log_callback=None):
    """
    Elimina todo lo anterior al primer dato distinto de "00" 
    que esté precedido por al menos 312 "00"
    """
    # Buscar secuencia de al menos 312 "00" consecutivos
    secuencia_00 = b'\x00' * 312
    pos_secuencia = data.find(secuencia_00)
    
    if pos_secuencia == -1:
        msg = "No se encontró una secuencia de 312 '00' consecutivos"
        if log_callback:
            log_callback(msg)
        return data
    
    # Buscar el primer byte distinto de "00" después de la secuencia
    pos_final_secuencia = pos_secuencia + 312
    pos_primer_no_00 = pos_final_secuencia
    
    while pos_primer_no_00 < len(data) and data[pos_primer_no_00] == 0:
        pos_primer_no_00 += 1
    
    # Si encontramos un byte distinto de 00, cortamos desde ahí
    if pos_primer_no_00 < len(data):
        msg = (f"Encontrado byte no-00 en posición: 0x{pos_primer_no_00:x}\n"
               f"Valor del byte: 0x{data[pos_primer_no_00]:02x}")
        if log_callback:
            log_callback(msg)
        return data[pos_primer_no_00:]
    else:
        msg = "No se encontró ningún byte distinto de 00 después de la secuencia"
        if log_callback:
            log_callback(msg)
        return data

# =============================================================================
# PARTE 2: COMUNICACIÓN CON ESP32
# =============================================================================

class ESP32ProtocolCommunicator:
    def __init__(self, port=None, baudrate=115200):
        self.port = port
        self.baudrate = baudrate
        self.ser = None
        self.is_connected = False
        
        # Constantes del protocolo
        self.START_BYTE = 0xAA
        self.END_BYTE = 0x55
        self.CMD_STORE_DATA = 0x01
        self.CMD_READ_DATA = 0x02
        self.CMD_CLEAR_MEMORY = 0x03
        self.CMD_GET_STATUS = 0x04
        self.CMD_SEND_PARALLEL = 0x05  # Nuevo comando para disparar el envío paralelo
    
    def detect_esp32_port(self):
        ports = serial.tools.list_ports.comports()
        
        for port in ports:
            description = port.description.upper()
            if any(keyword in description for keyword in ['USB', 'SERIAL', 'CP210', 'CH340', 'ESP']):
                return port.device
        
        return None
    
    def connect(self):
        if self.port is None:
            self.port = self.detect_esp32_port()
            if self.port is None:
                return False, "No se encontró un puerto compatible"
        
        try:
            self.ser = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                timeout=5,
                write_timeout=5,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                bytesize=serial.EIGHTBITS,
                rtscts=False,
                dsrdtr=False
            )
            
            # Espera extendida para inicialización
            time.sleep(4)
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            
            self.is_connected = True
            
            # Leer mensaje de bienvenida de la ESP32
            time.sleep(2)
            if self.ser.in_waiting > 0:
                welcome_msg = self.ser.read(self.ser.in_waiting).decode('utf-8', errors='ignore')
                return True, f"Conexión establecida correctamente\nMensaje de la ESP32:\n{welcome_msg}"
            
            return True, "Conexión establecida correctamente"
            
        except serial.SerialException as e:
            return False, f"Error de conexión: {e}"
    
    def calculate_checksum(self, data):
        """Calcula checksum XOR de todos los bytes"""
        checksum = 0
        for byte in data:
            checksum ^= byte
        return checksum
    
    def build_packet(self, command, data_bytes=b''):
        """Construye paquete según el protocolo"""
        # Calcular longitud (2 bytes: high y low)
        length = len(data_bytes)
        length_high = (length >> 8) & 0xFF
        length_low = length & 0xFF
        
        # Construir datos para checksum (comando + longitud + datos)
        checksum_data = bytes([command, length_high, length_low]) + data_bytes
        checksum = self.calculate_checksum(checksum_data)
        
        # Paquete completo
        packet = (bytes([self.START_BYTE, command, length_high, length_low]) + 
                 data_bytes + 
                 bytes([checksum, self.END_BYTE]))
        
        return packet

    def send_parallel_command(self, log_callback=None):
        """Envía el comando CMD_SEND_PARALLEL para disparar el envío paralelo en la ESP32"""
        if not self.is_connected:
            if log_callback:
                log_callback("❌ No hay conexión con la ESP32")
            return False
        try:
            if log_callback:
                log_callback("📤 Enviando comando CMD_SEND_PARALLEL (0x05)...")
            packet = self.build_packet(self.CMD_SEND_PARALLEL)

            # Limpiamos el buffer de entrada para leer solo la respuesta relevante
            self.ser.reset_input_buffer()
            self.ser.write(packet)
            self.ser.flush()

            # Esperamos respuesta corta del ESP32
            time.sleep(2)
            response_lines = []
            start_time = time.time()
            while time.time() - start_time < 4:
                if self.ser.in_waiting > 0:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if line:
                        response_lines.append(line)
                        if log_callback:
                            log_callback(f"   ← {line}")
                        # Mensajes típicos del firmware al recibir este comando
                        if any(keyword in line for keyword in [
                            "COMANDO DE ENVÍO PARALELO", 
                            "Envío paralelo completado",
                            "No hay datos almacenados"
                        ]):
                            break
                else:
                    time.sleep(0.1)
            if not response_lines and log_callback:
                log_callback("   ⏳ No se recibió respuesta al CMD_SEND_PARALLEL")
            return True
        except Exception as e:
            if log_callback:
                log_callback(f"❌ Error enviando CMD_SEND_PARALLEL: {e}")
            return False
    
    def send_hex_data_protocol(self, hex_string, log_callback=None):
        """Envía datos HEX usando el protocolo empaquetado (SOLO almacena)"""
        if not self.is_connected:
            if log_callback:
                log_callback("❌ No hay conexión con la ESP32")
            return False
        
        try:
            log_lines = []
            
            def log(msg):
                if log_callback:
                    log_callback(msg)
                log_lines.append(msg)
            
            log("🚀 ENVÍO CON PROTOCOLO - ALMACENAMIENTO (CMD_STORE_DATA)")
            
            # Limpiar y validar HEX
            clean_hex = hex_string.replace(" ", "").replace("0x", "").replace(",", "").upper()
            
            if len(clean_hex) == 0:
                log("❌ Error: No se ingresaron datos")
                return False
                
            if len(clean_hex) % 2 != 0:
                log("❌ Error: El string HEX debe tener longitud par")
                return False
            
            if not all(c in "0123456789ABCDEF" for c in clean_hex):
                log("❌ Error: Caracteres HEX no válidos")
                return False
            
            # Convertir a bytes
            data_bytes = binascii.unhexlify(clean_hex)
            
            log(f"📤 Datos a enviar: {len(data_bytes)} bytes")
            log(f"🔢 HEX: {clean_hex[:100]}..." if len(clean_hex) > 100 else f"🔢 HEX: {clean_hex}")
            
            # Construir paquete
            packet = self.build_packet(self.CMD_STORE_DATA, data_bytes)
            
            log(f"📦 Paquete completo ({len(packet)} bytes)")
            log(f"   {packet.hex().upper()}")
            log("🔍 Estructura desglosada:")
            log(f"   [AA] Start")
            log(f"   [01] Comando Store")
            log(f"   [{packet[2]:02X}{packet[3]:02X}] Longitud: {len(data_bytes)} bytes")
            log(f"   [Data] {len(data_bytes)} bytes de payload")
            log(f"   [{packet[-2]:02X}] Checksum")
            log(f"   [55] End")
            
            # ENVÍO
            log("📤 Enviando paquete CMD_STORE_DATA...")
            self.ser.reset_input_buffer()
            time.sleep(0.5)
            
            # Enviar todo el paquete de una vez
            bytes_written = self.ser.write(packet)
            self.ser.flush()
            
            log(f"✅ {bytes_written} bytes escritos en el puerto")
            
            # Esperar y leer respuesta
            log("📥 Esperando respuesta de la ESP32 al almacenamiento...")
            time.sleep(3)
            
            response_lines = []
            start_time = time.time()
            while time.time() - start_time < 5:
                if self.ser.in_waiting > 0:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if line:
                        response_lines.append(line)
                        log(f"   ← {line}")
                    # Si recibimos un mensaje de error o éxito, salir
                    if any(keyword in line for keyword in ["ERROR", "ALMACENADOS", "CORRECTAMENTE"]):
                        break
                else:
                    time.sleep(0.1)
            
            if not response_lines:
                log("   ⏳ No se recibió respuesta de la ESP32")
            
            # Verificar si hubo éxito en el almacenamiento
            success = any("ALMACENADOS" in line or "CORRECTAMENTE" in line for line in response_lines)

            if success:
                log("✅ Datos almacenados correctamente en la ESP32")
            else:
                log("❌ El ESP32 no confirmó almacenamiento correcto")

            # IMPORTANTE: aquí NO se envía CMD_SEND_PARALLEL.
            # Eso queda a cargo del botón "Enviar Paralelo" en la GUI.

            return success
            
        except Exception as e:
            if log_callback:
                log_callback(f"❌ Error enviando datos: {e}")
            return False
    
    def read_memory_protocol(self, log_callback=None):
        """Lee memoria usando protocolo"""
        if not self.is_connected:
            if log_callback:
                log_callback("❌ No hay conexión con la ESP32")
            return None
        
        try:
            if log_callback:
                log_callback("📖 Solicitando datos almacenados...")
            packet = self.build_packet(self.CMD_READ_DATA)
            
            self.ser.reset_input_buffer()
            self.ser.write(packet)
            self.ser.flush()
            
            time.sleep(2)
            
            response = ""
            start_time = time.time()
            while time.time() - start_time < 3:
                if self.ser.in_waiting > 0:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if line:
                        response += line + "\n"
                else:
                    time.sleep(0.1)
            
            return response if response else "No se recibieron datos"
            
        except Exception as e:
            if log_callback:
                log_callback(f"❌ Error leyendo memoria: {e}")
            return None
    
    def clear_memory_protocol(self, log_callback=None):
        """Limpia memoria usando protocolo"""
        if not self.is_connected:
            if log_callback:
                log_callback("❌ No hay conexión con ESP32")
            return False
        
        try:
            if log_callback:
                log_callback("🗑️ Solicitando limpieza de memoria...")
            packet = self.build_packet(self.CMD_CLEAR_MEMORY)
            
            self.ser.reset_input_buffer()
            self.ser.write(packet)
            self.ser.flush()
            
            time.sleep(2)
            
            if self.ser.in_waiting > 0:
                response = self.ser.read(self.ser.in_waiting).decode('utf-8', errors='ignore')
                if log_callback:
                    log_callback("📋 Respuesta:")
                    for line in response.split('\n'):
                        if line.strip():
                            log_callback(f"   {line}")
            
            return True
            
        except Exception as e:
            if log_callback:
                log_callback(f"❌ Error limpiando memoria: {e}")
            return False
    
    def get_status_protocol(self, log_callback=None):
        """Obtiene estado del sistema usando protocolo"""
        if not self.is_connected:
            if log_callback:
                log_callback("❌ No hay conexión con la ESP32")
            return None
        
        try:
            if log_callback:
                log_callback("📊 Solicitando estado del sistema...")
            packet = self.build_packet(self.CMD_GET_STATUS)
            
            self.ser.reset_input_buffer()
            self.ser.write(packet)
            self.ser.flush()
            
            time.sleep(2)
            
            response = ""
            start_time = time.time()
            while time.time() - start_time < 3:
                if self.ser.in_waiting > 0:
                    line = self.ser.readline().decode('utf-8', errors='ignore').strip()
                    if line:
                        response += line + "\n"
                else:
                    time.sleep(0.1)
            
            return response if response else "No se recibió estado"
            
        except Exception as e:
            if log_callback:
                log_callback(f"❌ Error obteniendo estado: {e}")
            return None

    def disconnect(self):
        """Cierra la conexión"""
        if self.ser and self.ser.is_open:
            self.ser.close()
            self.is_connected = False

# =============================================================================
# INTERFAZ GRÁFICA CON TKINTER
# =============================================================================

class ESP32GUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Extractor EXE + Comunicador ESP32")
        self.root.geometry("900x700")
        
        # Instancia del comunicador ESP32
        self.esp32 = ESP32ProtocolCommunicator()
        
        self.create_widgets()
    
    def create_widgets(self):
        # Notebook (pestañas)
        notebook = ttk.Notebook(self.root)
        
        # Pestaña 1: Extracción EXE
        tab1 = ttk.Frame(notebook)
        self.create_extraction_tab(tab1)
        
        # Pestaña 2: Comunicación ESP32
        tab2 = ttk.Frame(notebook)
        self.create_communication_tab(tab2)
        
        # Pestaña 3: Procesamiento Directo
        tab3 = ttk.Frame(notebook)
        self.create_direct_processing_tab(tab3)

        # Pestaña 4: Acerca de
        tab4 = ttk.Frame(notebook)
        self.create_about_tab(tab4)
        
        notebook.add(tab1, text="Extracción EXE")
        notebook.add(tab2, text="Comunicación ESP32")
        notebook.add(tab3, text="Procesamiento Directo")
        notebook.add(tab4, text="Acerca de")
        notebook.pack(expand=True, fill='both', padx=10, pady=10)
        
        # Área de log
        log_frame = ttk.LabelFrame(self.root, text="Log de Actividad", padding=10)
        log_frame.pack(fill='both', expand=True, padx=10, pady=10)
        
        self.log_area = scrolledtext.ScrolledText(log_frame, height=15, wrap=tk.WORD)
        self.log_area.pack(fill='both', expand=True)
        
        # Botón para limpiar log
        ttk.Button(log_frame, text="Limpiar Log", command=self.clear_log).pack(pady=5)
    
    def create_extraction_tab(self, parent):
        # Widgets para extracción EXE
        ttk.Label(parent, text="Archivo EXE:").grid(row=0, column=0, padx=5, pady=5, sticky='w')
        self.exe_entry = ttk.Entry(parent, width=60)
        self.exe_entry.grid(row=0, column=1, padx=5, pady=5)
        ttk.Button(parent, text="Examinar", command=self.browse_exe).grid(row=0, column=2, padx=5, pady=5)
        
        ttk.Label(parent, text="Archivo salida TXT:").grid(row=1, column=0, padx=5, pady=5, sticky='w')
        self.txt_entry = ttk.Entry(parent, width=60)
        self.txt_entry.grid(row=1, column=1, padx=5, pady=5)
        ttk.Button(parent, text="Examinar", command=self.browse_txt).grid(row=1, column=2, padx=5, pady=5)
        
        ttk.Button(parent, text="Extraer Datos", command=self.extract_data).grid(row=2, column=1, pady=20)
    
    def create_communication_tab(self, parent):
        # Frame para conexión
        conn_frame = ttk.LabelFrame(parent, text="Conexión ESP32", padding=10)
        conn_frame.grid(row=0, column=0, columnspan=2, padx=5, pady=5, sticky='ew')
        
        ttk.Button(conn_frame, text="Conectar ESP32", command=self.connect_esp32).pack(side='left', padx=5)
        ttk.Button(conn_frame, text="Desconectar", command=self.disconnect_esp32).pack(side='left', padx=5)
        self.connection_status = ttk.Label(conn_frame, text="Desconectado", foreground='red')
        self.connection_status.pack(side='left', padx=20)
        
        # Frame para envío de datos
        send_frame = ttk.LabelFrame(parent, text="Envío de Datos HEX", padding=10)
        send_frame.grid(row=1, column=0, columnspan=2, padx=5, pady=5, sticky='ew')
        
        ttk.Label(send_frame, text="Datos HEX:").grid(row=0, column=0, sticky='w')
        self.hex_text = scrolledtext.ScrolledText(send_frame, height=8, width=60)
        self.hex_text.grid(row=1, column=0, columnspan=3, padx=5, pady=5, sticky='ew')
        
        ttk.Button(send_frame, text="Enviar Datos HEX", command=self.send_hex).grid(row=2, column=0, pady=5)
        ttk.Button(send_frame, text="Cargar desde Archivo", command=self.load_hex_file).grid(row=2, column=1, padx=5, pady=5)
        ttk.Button(send_frame, text="Limpiar", command=self.clear_hex).grid(row=2, column=2, padx=5, pady=5)
        
        # Frame para operaciones
        ops_frame = ttk.LabelFrame(parent, text="Operaciones ESP32", padding=10)
        ops_frame.grid(row=2, column=0, columnspan=2, padx=5, pady=5, sticky='ew')
        
        ttk.Button(ops_frame, text="Leer Memoria", command=self.read_memory).pack(side='left', padx=5)
        ttk.Button(ops_frame, text="Limpiar Memoria", command=self.clear_memory).pack(side='left', padx=5)
        ttk.Button(ops_frame, text="Ver Estado", command=self.get_status).pack(side='left', padx=5)
        ttk.Button(ops_frame, text="Enviar Paralelo", command=self.send_parallel).pack(side='left', padx=5)
    
    def create_direct_processing_tab(self, parent):
        ttk.Label(parent, text="Procesamiento Directo EXE → ESP32", font=('Arial', 12, 'bold')).grid(row=0, column=0, columnspan=3, pady=10)
        
        ttk.Label(parent, text="Archivo EXE:").grid(row=1, column=0, padx=5, pady=5, sticky='w')
        self.direct_exe_entry = ttk.Entry(parent, width=60)
        self.direct_exe_entry.grid(row=1, column=1, padx=5, pady=5)
        ttk.Button(parent, text="Examinar", command=self.browse_direct_exe).grid(row=1, column=2, padx=5, pady=5)
        
        ttk.Button(parent, text="Procesar y Enviar Directamente a ESP32", 
                  command=self.process_and_send_directly, 
                  style='Accent.TButton').grid(row=2, column=1, pady=20)
        
        ttk.Label(parent, text="Esta función extraerá los datos del EXE y los enviará directamente a la ESP32", 
                 foreground='gray').grid(row=3, column=0, columnspan=3, pady=5)
        
    def create_about_tab(self, parent):
        # Título principal
        title_label = ttk.Label(parent, text="Información del Proyecto", 
                            font=('Arial', 16, 'bold'))
        title_label.pack(pady=20)
        
        # Información de integrantes
        info_text = """
            Integrantes del proyecto:
            • Juan David Olarte Pabón, 1162074
            • Deyson Iván Llanes Suárez, 1162067  
            • Cristian David Alvarado Hernández, 1162018

            Profesor:
            MSc. Sergio Iván Quintero Ayala

            Grupo A3

            Arquitectura de Computadores
            Ingeniería Electrónica
            Universidad Francisco de Paula Santander
            """
        info_label = ttk.Label(parent, text=info_text, justify=tk.LEFT,
                            font=('Arial', 11))
        info_label.pack(pady=20)
    
        # Separador
        separator = ttk.Separator(parent, orient='horizontal')
        separator.pack(fill='x', padx=20, pady=20)
        
        # Información del programa
        program_info = "Extractor EXE + Comunicador ESP32\nVersión 1.0"
        program_label = ttk.Label(parent, text=program_info, 
                                font=('Arial', 10, 'italic'))
        program_label.pack(pady=10)
    
    def browse_exe(self):
        filename = filedialog.askopenfilename(filetypes=[("EXE files", "*.exe")])
        if filename:
            self.exe_entry.delete(0, tk.END)
            self.exe_entry.insert(0, filename)
    
    def browse_txt(self):
        filename = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text files", "*.txt")])
        if filename:
            self.txt_entry.delete(0, tk.END)
            self.txt_entry.insert(0, filename)
    
    def browse_direct_exe(self):
        filename = filedialog.askopenfilename(filetypes=[("EXE files", "*.exe")])
        if filename:
            self.direct_exe_entry.delete(0, tk.END)
            self.direct_exe_entry.insert(0, filename)
    
    def extract_data(self):
        archivo_exe = self.exe_entry.get()
        archivo_salida = self.txt_entry.get()
        
        if not archivo_exe or not archivo_salida:
            messagebox.showerror("Error", "Por favor selecciona archivo EXE y archivo de salida")
            return
        
        def worker():
            self.log("🔄 Iniciando extracción de datos...")
            success = buscar_y_cortar_despues_f4(archivo_exe, archivo_salida, self.log)
            if success:
                self.log("✅ Extracción completada exitosamente")
                messagebox.showinfo("Éxito", "Datos extraídos correctamente")
            else:
                self.log("❌ Error en la extracción")
                messagebox.showerror("Error", "No se pudieron extraer los datos")
        
        threading.Thread(target=worker, daemon=True).start()
    
    def connect_esp32(self):
        def worker():
            self.log("🔌 Conectando con ESP32...")
            success, message = self.esp32.connect()
            if success:
                self.log("✅ " + message)
                self.connection_status.config(text="Conectado", foreground='green')
                messagebox.showinfo("Conexión", "Conectado al ESP32 correctamente")
            else:
                self.log("❌ " + message)
                self.connection_status.config(text="Error", foreground='red')
                messagebox.showerror("Error", "No se pudo conectar al ESP32")
        
        threading.Thread(target=worker, daemon=True).start()
    
    def disconnect_esp32(self):
        self.esp32.disconnect()
        self.connection_status.config(text="Desconectado", foreground='red')
        self.log("🔌 Desconectado del ESP32")
    
    def send_hex(self):
        hex_data = self.hex_text.get("1.0", tk.END).strip()
        if not hex_data:
            messagebox.showerror("Error", "Por favor ingresa datos HEX")
            return
        
        if not self.esp32.is_connected:
            messagebox.showerror("Error", "No hay conexión con ESP32")
            return
        
        def worker():
            self.log("📤 Enviando datos HEX (CMD_STORE_DATA)...")
            success = self.esp32.send_hex_data_protocol(hex_data, self.log)
            if success:
                self.log("✅ Datos enviados y almacenados exitosamente. Ahora puedes pulsar 'Enviar Paralelo'.")
            else:
                self.log("❌ Error enviando datos")
        
        threading.Thread(target=worker, daemon=True).start()
    
    def send_parallel(self):
        if not self.esp32.is_connected:
            messagebox.showerror("Error", "No hay conexión con ESP32")
            return
        
        def worker():
            self.log("📤 Enviando comando de envío paralelo (CMD_SEND_PARALLEL)...")
            success = self.esp32.send_parallel_command(self.log)
            if success:
                self.log("✅ Comando CMD_SEND_PARALLEL enviado")
            else:
                self.log("❌ Error enviando comando CMD_SEND_PARALLEL")
        
        threading.Thread(target=worker, daemon=True).start()
    
    def load_hex_file(self):
        filename = filedialog.askopenfilename(filetypes=[("Text files", "*.txt")])
        if filename:
            try:
                with open(filename, 'r') as f:
                    hex_data = f.read()
                self.hex_text.delete("1.0", tk.END)
                self.hex_text.insert("1.0", hex_data)
                self.log(f"📁 Datos HEX cargados desde: {filename}")
            except Exception as e:
                messagebox.showerror("Error", f"No se pudo cargar el archivo: {e}")
    
    def clear_hex(self):
        self.hex_text.delete("1.0", tk.END)
    
    def read_memory(self):
        if not self.esp32.is_connected:
            messagebox.showerror("Error", "No hay conexión con ESP32")
            return
        
        def worker():
            self.log("📖 Leyendo memoria...")
            data = self.esp32.read_memory_protocol(self.log)
            if data:
                self.log(f"💾 Datos en memoria:\n{data}")
            else:
                self.log("❌ No se pudieron leer los datos")
        
        threading.Thread(target=worker, daemon=True).start()
    
    def clear_memory(self):
        if not self.esp32.is_connected:
            messagebox.showerror("Error", "No hay conexión con ESP32")
            return
        
        if messagebox.askyesno("Confirmar", "¿Estás seguro de que quieres limpiar la memoria?"):
            def worker():
                self.log("🗑️ Limpiando memoria...")
                success = self.esp32.clear_memory_protocol(self.log)
                if success:
                    self.log("✅ Memoria limpiada")
                else:
                    self.log("❌ Error limpiando memoria")
            
            threading.Thread(target=worker, daemon=True).start()
    
    def get_status(self):
        if not self.esp32.is_connected:
            messagebox.showerror("Error", "No hay conexión con ESP32")
            return
        
        def worker():
            self.log("📊 Solicitando estado...")
            status = self.esp32.get_status_protocol(self.log)
            if status:
                self.log(f"📊 Estado del sistema:\n{status}")
            else:
                self.log("❌ No se pudo obtener el estado")
        
        threading.Thread(target=worker, daemon=True).start()
    
    def process_and_send_directly(self):
        archivo_exe = self.direct_exe_entry.get()
        if not archivo_exe:
            messagebox.showerror("Error", "Por favor selecciona un archivo EXE")
            return
        
        if not self.esp32.is_connected:
            messagebox.showerror("Error", "No hay conexión con ESP32")
            return
        
        def worker():
            self.log("🔄 Procesando archivo EXE y enviando directamente...")
            
            try:
                with open(archivo_exe, 'rb') as f:
                    data = f.read()
            except Exception as e:
                self.log(f"❌ Error leyendo archivo: {e}")
                return
            
            # Patrones a buscar
            patron_final = bytes.fromhex('FB 52 03 04')
            patron_inicio = bytes.fromhex('90 90 90 90 90 F4')
            
            # Encontrar todas las ocurrencias del patrón final
            posiciones_final = []
            pos = 0
            while pos < len(data):
                pos = data.find(patron_final, pos)
                if pos == -1:
                    break
                posiciones_final.append(pos)
                pos += 1
            
            if not posiciones_final:
                self.log("❌ No se encontró el patrón FB 52 03 04")
                return
            
            # Buscar desde la última ocurrencia hacia atrás
            for pos_final in reversed(posiciones_final):
                pos_inicio = 0
                encontrado = False
                
                while pos_inicio < pos_final:
                    pos_inicio = data.find(patron_inicio, pos_inicio)
                    if pos_inicio == -1 or pos_inicio >= pos_final:
                        break
                    
                    # Calcular región entre patrones
                    inicio_region = pos_inicio + len(patron_inicio)
                    fin_region = pos_final
                    region = data[inicio_region:fin_region]
                    
                    # Contar bytes 00 en la región
                    count_00 = region.count(b'\x00')
                    
                    # Verificar condición (entre 0 y 10 bytes 00)
                    if 0 <= count_00 <= 10:
                        encontrado = True
                        break
                    
                    pos_inicio += 1
                
                if encontrado:
                    # Cortar justo después del F4
                    pos_corte = pos_inicio + len(patron_inicio)
                    bytes_guardados = data[:pos_corte]
                    
                    # Aplicar segundo corte
                    bytes_finales = aplicar_segundo_corte(bytes_guardados, self.log)
                    
                    # Convertir a hexadecimal
                    hex_str = bytes_finales.hex()
                    hex_formateado = ' '.join(hex_str[i:i+2] for i in range(0, len(hex_str), 2))
                    
                    self.log(f"✅ Datos extraídos: {len(bytes_finales)} bytes")
                    
                    # Enviar directamente a la ESP32 (solo almacena)
                    success = self.esp32.send_hex_data_protocol(hex_formateado, self.log)
                    if success:
                        self.log("✅ Procesamiento y almacenamiento completados. Luego puedes usar 'Enviar Paralelo'.")
                    else:
                        self.log("❌ Error en el envío de datos")
                    return
            
            self.log("❌ No se encontró ninguna ocurrencia que cumpla todas las condiciones")
        
        threading.Thread(target=worker, daemon=True).start()
    
    def log(self, message):
        def update_log():
            self.log_area.insert(tk.END, f"{message}\n")
            self.log_area.see(tk.END)
            self.log_area.update_idletasks()
        
        self.root.after(0, update_log)
    
    def clear_log(self):
        self.log_area.delete("1.0", tk.END)

# =============================================================================
# EJECUCIÓN PRINCIPAL
# =============================================================================

if __name__ == "__main__":
    # Configurar estilo para botones (para alta DPI en Windows)
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except:
        pass
    
    root = tk.Tk()
    
    # Configurar estilo
    style = ttk.Style()
    style.configure('Accent.TButton', font=('Arial', 10, 'bold'))
    
    app = ESP32GUI(root)
    root.mainloop()
