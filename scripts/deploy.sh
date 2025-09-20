#!/bin/bash

# Complete deployment script for QA Voice Agent Analytics
# Deploys both backend (FastAPI) and frontend (Next.js) to Vercel

set -e  # Exit on any error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Function to print colored output
print_status() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

print_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Function to check if command exists
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# Function to check Vercel CLI and login
check_vercel() {
    print_status "Checking Vercel CLI..."

    if ! command_exists vercel; then
        print_error "Vercel CLI not found. Installing..."
        npm install -g vercel
    fi

    if ! vercel whoami >/dev/null 2>&1; then
        print_warning "Not logged into Vercel. Please login:"
        vercel login
    fi

    print_success "Vercel CLI ready"
}

# Function to deploy backend
deploy_backend() {
    print_status "Deploying FastAPI backend..."

    cd ../backend

    # Deploy to Vercel
    if vercel --prod; then
        # Get the deployment URL
        BACKEND_URL=$(vercel ls | grep -E "https://.*\.vercel\.app" | head -1 | awk '{print $2}')

        if [ -z "$BACKEND_URL" ]; then
            print_warning "Could not automatically detect backend URL"
            read -p "Please enter your backend Vercel URL: " BACKEND_URL
        fi

        print_success "Backend deployed to: $BACKEND_URL"

        # Test the backend
        print_status "Testing backend health..."
        if curl -s "$BACKEND_URL/health" >/dev/null 2>&1; then
            print_success "Backend health check passed"
        else
            print_warning "Backend health check failed - this is normal for new deployments"
        fi

        cd ../scripts
        echo "$BACKEND_URL"
    else
        print_error "Backend deployment failed"
        cd ../scripts
        return 1
    fi
}

# Function to deploy frontend
deploy_frontend() {
    local backend_url="$1"

    print_status "Deploying Next.js frontend..."

    cd ../dashboard

    # Set environment variables for deployment
    export FASTAPI_URL="$backend_url"
    export NODE_ENV="production"

    # Deploy to Vercel
    if vercel --prod; then
        # Get the deployment URL
        FRONTEND_URL=$(vercel ls | grep -E "https://.*\.vercel\.app" | head -1 | awk '{print $2}')

        if [ -z "$FRONTEND_URL" ]; then
            print_warning "Could not automatically detect frontend URL"
            read -p "Please enter your frontend Vercel URL: " FRONTEND_URL
        fi

        print_success "Frontend deployed to: $FRONTEND_URL"
        cd ../scripts
        echo "$FRONTEND_URL"
    else
        print_error "Frontend deployment failed"
        cd ../scripts
        return 1
    fi
}

# Function to configure environment variables
configure_env() {
    local backend_url="$1"
    local frontend_url="$2"

    print_status "Configuring environment variables..."

    echo ""
    echo "========================================="
    echo "ENVIRONMENT VARIABLE CONFIGURATION"
    echo "========================================="
    echo ""
    echo "You need to set these environment variables in your Vercel dashboard:"
    echo ""
    echo "FRONTEND PROJECT ($frontend_url):"
    echo "   FASTAPI_URL=$backend_url"
    echo "   NODE_ENV=production"
    echo ""
    echo "BACKEND PROJECT ($backend_url):"
    echo "   FRONTEND_URL=$frontend_url"
    echo "   PYTHONPATH=/var/task"
    echo "   OUTPUTS_PATH=/tmp"
    echo ""
    echo "To set these:"
    echo "1. Go to Vercel Dashboard → Your Project → Settings → Environment Variables"
    echo "2. Add the variables listed above"
    echo "3. Redeploy both projects"
    echo ""
    echo "========================================="
    echo ""
}

# Function to test deployment
test_deployment() {
    local backend_url="$1"
    local frontend_url="$2"

    print_status "Testing deployment..."

    # Test backend
    if curl -s "$backend_url/health" >/dev/null 2>&1; then
        print_success "Backend API is responding"
    else
        print_warning "Backend API not responding (may take a few minutes to activate)"
    fi

    # Test frontend
    if curl -s "$frontend_url" >/dev/null 2>&1; then
        print_success "Frontend is responding"
    else
        print_warning "Frontend not responding (may take a few minutes to activate)"
    fi

    echo ""
    echo "Test URLs:"
    echo "   Frontend: $frontend_url"
    echo "   Backend API: $backend_url"
    echo "   API Docs: $backend_url/docs"
    echo ""
}

# Function to show next steps
show_next_steps() {
    local backend_url="$1"
    local frontend_url="$2"

    echo ""
    echo "========================================="
    echo "DEPLOYMENT COMPLETE!"
    echo "========================================="
    echo ""
    echo "✅ Backend deployed: $backend_url"
    echo "✅ Frontend deployed: $frontend_url"
    echo ""
    echo "📋 NEXT STEPS:"
    echo ""
    echo "1. ✅ Set environment variables in Vercel dashboard"
    echo "2. ✅ Wait 2-3 minutes for deployments to activate"
    echo "3. ✅ Test the application:"
    echo "   - Visit: $frontend_url"
    echo "   - Upload a transcript file"
    echo "   - Check analytics appear in dashboard"
    echo ""
    echo "🔧 TROUBLESHOOTING:"
    echo ""
    echo "If something doesn't work:"
    echo "• Check Vercel function logs: vercel logs"
    echo "• Test API endpoints: curl $backend_url/health"
    echo "• Verify environment variables are set correctly"
    echo ""
    echo "📞 SUPPORT:"
    echo "• Vercel Docs: https://vercel.com/docs"
    echo "• Check CORS settings if you see cross-origin errors"
    echo ""
}

# Main deployment flow
main() {
    echo ""
    echo "🚀 QA Voice Agent Analytics - Complete Deployment"
    echo "=================================================="
    echo ""

    # Check prerequisites
    check_vercel

    # Deploy backend first
    if BACKEND_URL=$(deploy_backend); then
        echo ""

        # Deploy frontend
        if FRONTEND_URL=$(deploy_frontend "$BACKEND_URL"); then
            echo ""

            # Configure environment
            configure_env "$BACKEND_URL" "$FRONTEND_URL"

            # Test deployment
            test_deployment "$BACKEND_URL" "$FRONTEND_URL"

            # Show next steps
            show_next_steps "$BACKEND_URL" "$FRONTEND_URL"

        else
            print_error "Frontend deployment failed"
            exit 1
        fi
    else
        print_error "Backend deployment failed"
        exit 1
    fi
}

# Show usage if help is requested
if [ "$1" = "--help" ] || [ "$1" = "-h" ]; then
    echo "QA Voice Agent Analytics - Deployment Script"
    echo ""
    echo "This script deploys both backend and frontend to Vercel."
    echo ""
    echo "Usage:"
    echo "  ./deploy.sh          # Deploy both services"
    echo "  ./deploy.sh --help   # Show this help"
    echo ""
    echo "Prerequisites:"
    echo "  - Node.js and npm installed"
    echo "  - Vercel CLI installed and logged in"
    echo "  - Backend and frontend code ready"
    echo ""
    exit 0
fi

# Run main deployment
main
