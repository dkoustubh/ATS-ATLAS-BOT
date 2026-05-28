import paramiko
import json

def inspect_gpu():
    host = "192.168.11.165"
    user = "ats"
    password = "1234"
    
    print(f"Connecting to GPU workstation {user}@{host}...")
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    try:
        ssh.connect(host, username=user, password=password, timeout=15)
        print("Connected successfully!")
        
        # 1. Run docker ps
        print("\n---> Running 'docker ps'...")
        stdin, stdout, stderr = ssh.exec_command("docker ps --format '{{.ID}}\t{{.Names}}\t{{.Ports}}\t{{.Status}}'")
        out = stdout.read().decode('utf-8').strip()
        err = stderr.read().decode('utf-8').strip()
        
        if out:
            print("Running Docker containers:")
            print(out)
        else:
            print("No running docker containers found or command failed.")
        if err:
            print("STDERR:")
            print(err)
            
        # 2. Check if pgvector is available inside docker images or containers
        print("\n---> Checking all docker containers...")
        stdin, stdout, stderr = ssh.exec_command("docker ps -a")
        print(stdout.read().decode('utf-8').strip())

    except Exception as e:
        print(f"Error: {e}")
    finally:
        ssh.close()

if __name__ == "__main__":
    inspect_gpu()
